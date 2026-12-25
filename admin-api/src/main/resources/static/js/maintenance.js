(() => {
    const status = document.getElementById('delivery');
    const button = document.getElementById('checkDelivery');
    const url = document.getElementById('publicFile').href;
    const expected = JSON.parse(status.dataset.expected);

    async function check() {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 5000);
        button.disabled = true;
        status.textContent = '공개 파일을 확인하고 있습니다.';
        try {
            const response = await fetch(url, {
                credentials: 'omit', cache: 'no-store', signal: controller.signal
            });
            if (!response.ok) throw new Error();
            const actual = await response.json();
            const matches = ['announceAt', 'startAt', 'endAt', 'message']
                .every(key => actual[key] === expected[key]);
            status.textContent = matches
                ? '공개 파일과 이 화면의 일정이 일치합니다.'
                : '공개 파일이 다릅니다. 잠시 후 페이지를 새로고침해 주세요.';
        } catch {
            status.textContent = '공개 상태를 확인하지 못했습니다. 파일 접근 권한과 브라우저 접근 설정을 확인해 주세요.';
        } finally {
            clearTimeout(timer);
            button.disabled = false;
        }
    }
    button.addEventListener('click', check);
    check();
})();
