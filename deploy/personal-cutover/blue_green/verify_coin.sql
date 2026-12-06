-- @opened_at은 새 운영 API가 트래픽을 받은 UTC 시각이다. 개인 식별값은 출력하지 않는다.
SET SESSION time_zone = '+00:00';
START TRANSACTION READ ONLY;
WITH reservations AS (
    SELECT r.user_id, COUNT(*) AS requests,
           SUM(r.payment_amount = 100) AS hundred_coin_requests,
           SUM(r.status = 'SPENT' AND j.status = 'SUCCEEDED' AND j.user_item_id IS NOT NULL) AS delivered,
           SUM(r.status = 'RELEASED' AND j.status = 'FAILED') AS released
    FROM furniture_credit_reservations r
    JOIN furniture_generation_jobs j ON j.id = r.job_id AND j.user_id = r.user_id
    WHERE r.created_at >= @opened_at AND r.payment_type = 'COIN'
    GROUP BY r.user_id
), entries AS (
    SELECT user_id,
           SUM(reason = 'FURNITURE_GENERATION') AS charges,
           SUM(reason = 'FURNITURE_GENERATION' AND amount = -100) AS exact_charges,
           SUM(reason = 'FURNITURE_GENERATION_REFUND' AND amount = 100) AS exact_refunds
    FROM wallet_histories
    WHERE created_at >= @opened_at AND currency_type = 'COIN' AND source_type = 'FURNITURE_GENERATION'
    GROUP BY user_id
)
SELECT JSON_OBJECT(
    'coinRequests', COALESCE(SUM(r.requests), 0),
    'oneRequestOneChargeDelivered', COALESCE(SUM(r.requests = 1 AND r.hundred_coin_requests = 1
        AND r.delivered = 1 AND e.charges = 1 AND e.exact_charges = 1 AND e.exact_refunds = 0), 0),
    'oneRequestOneChargeRefunded', COALESCE(SUM(r.requests = 1 AND r.hundred_coin_requests = 1
        AND r.released = 1 AND e.charges = 1 AND e.exact_charges = 1 AND e.exact_refunds = 1), 0)
)
FROM reservations r LEFT JOIN entries e ON e.user_id = r.user_id;
COMMIT;
