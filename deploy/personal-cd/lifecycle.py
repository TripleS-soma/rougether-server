"""정해진 CloudFormation 스택 한 개만 생성하고 공개 경로 복귀 후 회수한다."""

import datetime as dt
import ipaddress
import re
import time
from botocore.exceptions import ClientError
from infrastructure import ACCOUNT, AGENT_ROLE, REGION, STACK, STACK_ROLE, TEMP_NAME


def lookup(cf):
    try:
        (stack,) = cf.describe_stacks(StackName=STACK)["Stacks"]
        return stack
    except ClientError as e:
        if (
            e.response["Error"]["Code"] == "ValidationError"
            and "does not exist" in e.response["Error"]["Message"]
        ):
            return None
        raise


def checked_stack(stack, release):
    tags = {t["Key"]: t["Value"] for t in stack["Tags"]}
    if (
        stack["StackName"] != STACK
        or not stack["StackId"].startswith(
            f"arn:aws:cloudformation:{REGION}:{ACCOUNT}:stack/{STACK}/"
        )
        or tags.get("Release") != release
        or tags.get("Purpose") != "TransientBlueGreen"
        or stack.get("RoleARN") != f"arn:aws:iam::{ACCOUNT}:role/{STACK_ROLE}"
    ):
        raise RuntimeError("Unexpected stack ownership")


def provision(cf, ls, ssm, url, release):
    stack = lookup(cf)
    if not stack:
        # A manually created machine of the same name must never be adopted or deleted.
        try:
            ls.get_instance(instanceName=TEMP_NAME)
        except ClientError as e:
            if e.response["Error"]["Code"] not in (
                "NotFoundException",
                "ResourceNotFoundException",
            ):
                raise
        else:
            raise RuntimeError("Temporary name occupied outside the deployment stack")
        tags = [
            {"Key": "Project", "Value": "Rougether"},
            {"Key": "Purpose", "Value": "TransientBlueGreen"},
            {"Key": "Release", "Value": release},
        ]
        a = ssm.create_activation(
            DefaultInstanceName=TEMP_NAME,
            IamRole=AGENT_ROLE,
            RegistrationLimit=1,
            ExpirationDate=dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=25),
            Tags=tags,
        )
        values = {
            "Release": release,
            "ActivationId": a["ActivationId"],
            "ActivationCode": a["ActivationCode"],
        }
        cf.create_stack(
            StackName=STACK,
            TemplateURL=url,
            RoleARN=f"arn:aws:iam::{ACCOUNT}:role/{STACK_ROLE}",
            TimeoutInMinutes=20,
            OnFailure="DELETE",
            Tags=tags,
            Parameters=[
                {"ParameterKey": k, "ParameterValue": v} for k, v in values.items()
            ],
        )
    try:
        return wait_for_node(cf, ls, ssm, release)
    except Exception:
        # Only this invocation knows a freshly created stack has never received traffic.
        # A retried workflow must keep an existing slot until the origin proves the route.
        if not stack:
            owned = lookup(cf)
            if owned:
                checked_stack(owned, release)
                nodes = ssm.describe_instance_information(
                    Filters=[{"Key": "ActivationIds", "Values": [a["ActivationId"]]}]
                )["InstanceInformationList"]
                cleanup(cf, ls, ssm, release, [n["InstanceId"] for n in nodes])
        raise


def ensure_private_ports(ls):
    # CloudFormation은 빈 Ports 배열을 무시해 기본 포트를 남길 수 있다.
    def exposed():
        return any(
            p["state"] == "open"
            for p in ls.get_instance_port_states(instanceName=TEMP_NAME)["portStates"]
        )

    if not exposed():
        return
    ls.put_instance_public_ports(instanceName=TEMP_NAME, portInfos=[])
    for _ in range(30):
        time.sleep(2)
        if not exposed():
            return
    raise RuntimeError("Temporary public ports remain open")


def wait_for_node(cf, ls, ssm, release):
    for _ in range(220):
        stack = lookup(cf)
        if not stack:
            raise RuntimeError("Temporary stack no longer exists")
        checked_stack(stack, release)
        if stack["StackStatus"] == "CREATE_COMPLETE":
            break
        if stack["StackStatus"] != "CREATE_IN_PROGRESS":
            raise RuntimeError("Temporary stack " + stack["StackStatus"])
        time.sleep(4)
    else:
        raise TimeoutError("stack provisioning")
    instance = ls.get_instance(instanceName=TEMP_NAME)["instance"]
    labels = {t["key"]: t["value"] for t in instance["tags"]}
    machine = instance["supportCode"].split("/")[-1]
    ip = ipaddress.ip_address(instance["privateIpAddress"])
    if not (
        instance["bundleId"] == "medium_3_0"
        and instance["location"]["availabilityZone"] == REGION + "a"
        and re.fullmatch("i-[a-f0-9]{17}", machine)
        and ip in ipaddress.ip_network("172.26.0.0/16")
        and str(ip) != "172.26.10.189"
        and labels.get("Project") == "Rougether"
        and labels.get("Purpose") == "TransientBlueGreen"
        and labels.get("Release") == release
    ):
        raise RuntimeError("Temporary instance mismatch")
    ensure_private_ports(ls)
    for _ in range(135):
        nodes = ssm.describe_instance_information(
            Filters=[{"Key": "ActivationIds", "Values": [labels["Activation"]]}]
        )["InstanceInformationList"]
        if len(nodes) == 1 and nodes[0]["PingStatus"] == "Online":
            n = nodes[0]
            if (
                n["IPAddress"] != str(ip)
                or n["IamRole"] != AGENT_ROLE
                or not re.fullmatch("mi-[a-f0-9]{17}", n["InstanceId"])
            ):
                raise RuntimeError("Unexpected managed node")
            return n["InstanceId"], machine, str(ip)
        time.sleep(4)
    raise TimeoutError("temporary host registration")


def cleanup(cf, ls, ssm, release, nodes):
    stack = lookup(cf)
    checked_stack(stack, release)
    cf.delete_stack(StackName=stack["StackId"])
    cf.get_waiter("stack_delete_complete").wait(
        StackName=stack["StackId"], WaiterConfig={"Delay": 5, "MaxAttempts": 120}
    )
    try:
        ls.get_instance(instanceName=TEMP_NAME)
    except ClientError as e:
        if e.response["Error"]["Code"] not in (
            "NotFoundException",
            "ResourceNotFoundException",
        ):
            raise
    else:
        raise RuntimeError("Temporary instance still exists")
    for node in nodes:
        ssm.deregister_managed_instance(InstanceId=node)
