# Примеры SQL

Запросы предназначены для схемы `srb_public`. Они работают после импорта готового набора и в публичных представлениях генератора. Числовые ключи приведены для Full с seed 42.

## Клиенты и счета

```sql
-- Все счета клиента (1 клиент -> N счетов)
SELECT c.client_id, c.client_type, a.account_id, a.account_kind, a.currency_code, a.status
FROM srb_public.clients c JOIN srb_public.accounts a USING (client_id)
WHERE c.client_id = 1001;

-- Распределение клиентов по типам
SELECT client_type, count(*) FROM srb_public.clients GROUP BY 1 ORDER BY 1;
```

## Платежи и жизненный цикл

```sql
-- Все платежи клиента (входящие + исходящие по его счетам, без дублей payment_id)
SELECT DISTINCT p.*
FROM srb_public.payments p
LEFT JOIN srb_public.accounts sa ON sa.account_id = p.sender_account_id
LEFT JOIN srb_public.accounts ra ON ra.account_id = p.receiver_account_id
WHERE sa.client_id = 1001 OR ra.client_id = 1001;

-- Распределение статусов платежей
SELECT status, count(*) FROM srb_public.payments GROUP BY 1 ORDER BY 1;

-- История переходов одного платежа
SELECT seq, from_status, to_status, event_at, actor, reason
FROM srb_public.payment_lifecycle_events WHERE payment_id = 9001 ORDER BY seq;
```

## Бухгалтерия (двойная запись)

```sql
-- Проводки документа (Дт = Кт)
SELECT line_no, dc, amount, gl_account_code, account_id, posting_kind
FROM srb_public.postings WHERE doc_id = 11001 ORDER BY line_no;

-- Связь платёж <-> документ <-> проводки
SELECT p.payment_id, d.doc_id, d.doc_kind, j.doc_role, j.amount
FROM srb_public.accounting_doc_payments j
JOIN srb_public.payments p USING (payment_id)
JOIN srb_public.accounting_docs d USING (doc_id)
WHERE p.payment_id = 9001;

-- Обороты по счету
SELECT account_id,
       sum(CASE WHEN dc='CREDIT' THEN amount ELSE 0 END) AS credits,
       sum(CASE WHEN dc='DEBIT'  THEN amount ELSE 0 END) AS debits
FROM srb_public.postings WHERE account_id = 5001 GROUP BY 1;
```

## Остатки и выписки

```sql
-- Дневные остатки счёта (только дни с движением)
SELECT date, opening, credits, debits, closing, min_day, max_day
FROM srb_public.account_daily_state WHERE account_id = 5001 ORDER BY date;

-- Месячные итоги
SELECT month, credits, debits, closing_balance
FROM srb_public.monthly_statements_summary WHERE account_id = 5001 ORDER BY month;
```

## Аналитика

```sql
-- Сумма поручений с конечным статусом POSTED по месяцам (RUB)
SELECT date_trunc('month', posted_at) AS m, count(*), sum(amount)
FROM srb_public.payments WHERE status = 'POSTED' AND currency_code = '643' GROUP BY 1 ORDER BY 1;

-- Топ контрагентов по обороту
SELECT ec_id, tx_count, volume FROM srb_public.external_counterparties ORDER BY volume DESC LIMIT 10;
```
