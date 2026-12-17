# 03. Логическая модель данных

Канонические поля, типы и ограничения — 04_data_dictionary.md. Никакого DDL в текущем пакете. Все сущности ниже входят в core или служебный контур, кроме annotation pack. 

| Сущность | Ключ | Кардинальность и смысл |
|---|---|---|
| banks | bank_id | 1 свой + 120 внешних |
| currencies | currency_code | 643/840/978 |
| calendar | date | дата, рабочий день, праздник |
| chart_of_accounts | gl_account_code | минимальный набор 10 кодов; не бухгалтерская АБС |
| clients | client_id | 1 клиент → N счетов |
| accounts | account_id | FK client_id, bank_id, gl_account_id; уникальный номер |
| instruments | instrument_id | реестр реквизитов; без account_id |
| account_instruments | account_instrument_id | M:N с историей действия |
| external_counterparties | ec_id | внешние и технические контрагенты, nullable bank_id/instrument_id |
| sessions | session_id | клиентские сессии, 0..N платежей |
| payments | payment_id | одна запись платёжного намерения |
| payment_lifecycle_events | payment_id, seq | история переходов |
| accounting_docs | doc_id | одновалютный документ |
| accounting_doc_payments | payment_id, doc_id, doc_role | M:N и сумма компонента |
| postings | posting_id | FK doc_id; уникальная строка (doc_id,line_no); nullable account_id |
| account_opening_balances | account_id | одна исходная точка остатка на счёт |
| account_daily_state | account_id,date | только дни с движением |
| monthly_statements_summary | account_id,month | только месяцы с движением |
| requisite_registry | registry_id | производная агрегация реквизитов |
| statement_runs | request_id | параметры выписки |
| statement_rows | request_id,line_no | одна проводка по счёту — одна строка в рамках запроса |
| generation_runs | run_id | параметры и контрольные суммы |
| generation_run_chunks | run_id,chunk_day | состояние чанков |

## Идентификация
Пример: client_id=1001, account_id=5001 (карточный текущий), 5002 (текущий), 5003 (депозитный). У всех accounts.client_id=1001. Фильтр по client_id даёт все счета. account_id не идентификатор человека. OWN_ACCOUNT_TRANSFER: два разных счёта одного клиента; INTRABANK_TRANSFER: два счёта разных клиентов своего банка; INTERBANK_TRANSFER: внешний банковский расчёт. Не хранить общий payments.client_id.

## Канонические правила
- FK banks через bank_id, БИК — атрибут. Номер клиентского счёта 20 цифр, GL-код 5 цифр; accounts.gl_account_id ссылается на chart_of_accounts.gl_account_code (сохранённое имя FK, его значение именно код). postings.gl_account_code того же типа. Полноценный GL-лицевой счёт не моделируется.
- instruments UNIQUE(kind,normalized_value); hash не PK и не unique. Привязка [valid_from,valid_to) без пересечений для пары account_id/instrument_id; текущая iff valid_to NULL, одна активная на пару. Другие счета могут иметь тот же реквизит. Карта/телефон меняются закрытием старой привязки и созданием новой. 
- Уровни нумерации: payments (bank_id, календарная дата created_at, doc_no), accounting_docs (bank_id,doc_kind,doc_date,doc_no), postings (doc_id,line_no). У платежа нет doc_kind. Дата для индекса детерминирована часовым поясом (07). INN при наличии уникален в clients, с оговоркой модели одного клиентского профиля на идентификатор; отсутствующий ИНН не мешает уникальности.
- Однозначные стороны и матрица методов — 06. Бухгалтерская M:N и возвраты — 05. Связи между документом и платежом только через junction; linked_payment_id не возвращать. Технический документ без платежа: ноль junction-строк, не nullable payment_id на документе.
- Остатки: только исходный seed и проведённые строки по клиентскому счёту. Дни без движения не материализуются; opening выписки вычисляется as-of. 

## Горячие пути
accounts(client_id); payments(sender_account_id,posted_at), payments(receiver_account_id,posted_at), payments(batch_id), payments(receiver_instrument_id); postings(account_id,posted_at,doc_id,line_no), postings(doc_id,line_no) unique, postings(reversal_of_posting_id) при наличии; junction PK и индекс doc_id; account_instruments по instrument_id/valid_from и account_id/valid_from; instruments hash_value; daily/monthly по составному PK; statements по account_id/period и source_posting_id. Не дублировать индексы PK. Частичные индексы и индексы по выражению — отдельные CREATE INDEX в реализации, не UNIQUE constraint с WHERE. Межтабличные условия — валидатор/триггер, не подзапрос в CHECK. Проверка на PG16 обязательна в реализации.
