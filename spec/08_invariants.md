# 08. Каталог проверок и приёмка

Все проверки реализуются агентами после утверждения. Здесь спецификация, не отчёт о запуске. HARD: любое нарушение FAIL; REPORT: статистический отчёт с объяснением отклонений; RELEASE: блокирует публикацию, не разработку схемы. Обязательные этапы: DDL smoke, golden, demo, полный прогон, релиз. Для каждого FAIL выводить ключ записи, ожидаемое/фактическое и причину. Не маскировать ошибку подбором контрольных цифр.

| ID | Источник и условие PASS | Этап / класс |
|---|---|---|
| INV-KEYS | Все PK/unique/FK/nullable из 04, orphan 0. Отдельно clients/accounts 1:N; все счета принадлежат bank_id=1; несколько счетов одного клиента допустимы. | DDL/demo/full HARD |
| INV-INST | Интервалы привязки пары не пересекаются; is_current iff valid_to NULL; 1 активная на пару; один инструмент может иметь много счетов. Hash не уникален; сравнение идентичности по kind/value. | demo/full HARD |
| INV-MATRIX | Направление, стороны, client_id, сценарий, оси, currency и conditional поля строго 06; никакого self same-account. | golden/demo/full HARD |
| INV-LCE | Первый from=NEW, seq непрерывен, from=предыдущий to, переход в карте, время монотонно, статус=последний to, posted_at соответствует факту проведения; причины обязательны. | golden/demo/full HARD |
| INV-IDEM | idempotency_key уникален; области doc_no из 03; повтор чанка не дублирует строки, docs/postings не пишутся дважды. | DDL/demo/full HARD |
| INV-DOC-LEVEL | doc_kind допустим, doc_id/line_no уникальны, line_no 1..n; каждый документ ≥2 строк; нет linked_payment_id и payment_id в accounting_docs. | DDL/demo/full HARD |
| INV-2 | Каждый когда-либо POSTED платёж связан через PAYMENT_AMOUNT; для FX два документа, refund собственный REFUND_DOCUMENT; непроведённые без документов/проводок. Суммы ролей по 05; refund-source не двойной учёт. | golden/demo/full HARD |
| INV-2b | TECHNICAL_DOCUMENT без junction; банковская сторона с account_id NULL не требует фиктивного платежа. Клиентские строки соответствуют GL и валюте счёта. | demo/full HARD |
| INV-DEBEQ | Для каждого doc_id и валюты сумма DEBIT = CREDIT, все amount>0, currency совпадает с документом, posted_at::date соответствует doc_date. | golden/demo/full HARD |
| INV-ACQ | Один acquired payment в одном непустом batch; gross = sum распределений; net + fee = gross; торговец кредитован один раз; clearing по полному batch обнуляется. Не считать пустые торговые дни. | golden/demo/full HARD |
| INV-2c | REVERSAL_DOCUMENT уникально связан с оригиналом, обратные строки 1:1, сумма/валюта/счёт/GL совпадают, dc противоположен; исходная история сохранена. | golden/demo/full HARD |
| INV-REFUND | related_payment_id у возврата валиден; статус возвратного поручения POSTED; сумма всех исполненных возвратов <= principal; статусы оригинала верны; ссылки reversal NULL, reversal после refund запрещён. | golden/demo/full HARD |
| INV-1 | Каждый account имеет один seed; для каждого движения opening+credits-debits=closing; хронологическая сходимость; min/max включают все состояния; monthly вычислен из daily. | golden/demo/full HARD |
| INV-1c | Множество daily keys = DISTINCT(account_id,posted_at::date) клиентских postings. Seed не создаёт daily-строку без движения. N_daily ≤ N_client_postings. Monthly keys = distinct account/month с движением. | demo/full HARD |
| INV-1d | Баланс >=0 у обычного счёта; при overdraft >= -limit; нет проведённых операций вне дат действия и разрешённого статуса. | demo/full HARD |
| INV-7d | Выписка ровно соответствует клиентским postings за период; no duplicate source_posting_id в запросе; order/line_no непрерывны; один из debit/credit >0, второй 0; opening вычислен as-of; closing и running balance сходятся. | golden/demo/full HARD |
| INV-CAL | Даты в горизонте; зарплатные и acquiring рабочие даты по правилам календаря, value/posted/created в допустимом порядке; допустимые лаги 06. | demo/full HARD |
| INV-FORMAT | Проверены форматы/маски и домены, IP тип inet; алгоритмы ключей и нормативная семантика только после источника (12), статус «не проверено» не PASS нормативной проверки. | demo HARD; нормативы RELEASE |
| INV-BIC | Публичный BIC только при проверенном реестре/лицензии и проверке коллизий; иначе исключён, включая поля cash_out_terminal_bic/derived. | RELEASE |
| INV-DIST | Отчёт по оборотам и количеству операций на профиль, суммам, месяцам, количеству контрагентов, активным/неактивным счетам, зарплатным реестрам, доле повторяющихся сумм, выходным и сезонности. Сравнение с параметрами, не заявление о рынке. | demo/full REPORT |
| INV-VOL | 200k клиентов, 455k счетов и 11.2m payments для mixed/full; точные квоты 09; объёмы производных таблиц по факту; N_daily и N_monthly в математических границах. Не проверять произвольное старое число 44M. | full HARD |
| INV-EXP | При повторе seed/params/versions logical checksum совпадает, golden неизменны, checksum файлов совпадает с манифестом, контракты CSV/Parquet одинаковы по данным/типам. | demo/release HARD |
| INV-13 | В основной модели нет rule engine, scoring, алертов, решений или меток подозрительности. Annotation pack необязателен, FK только anno→core, нет грантов основному контуру; слова в описании запрета не нарушение. | DDL/demo HARD |
| INV-14 | Реальный CREATE на PostgreSQL 16 с ON_ERROR_STOP; нет подзапросов в CHECK, partial UNIQUE через индекс, все FK/индексы исполняемы; ошибочные fixtures отклоняются. | DDL smoke HARD |
| INV-18 | Реальных клиентских входных данных нет; публичный export allowlist, синтетические реквизиты маркированы; без доказательства безопасного диапазона/проверки не публиковать raw платёжные идентификаторы; хэш не гарантия анонимизации. | RELEASE |

Golden cases включают прямой внутрибанк/свои счета, внешнее направление, зарплатный пакет, T+1 и агрегат 5 операций, fold/standalone, полный reversal, два последовательных refund и превышение суммы (FAIL), FX 2 валюты, пустая выписка и отсутствие движения, овердрафт на границе/превышение, неверная ссылка и два active-интервала. Для golden тестируются конкретные ожидаемые проводки 05, а не только отсутствие исключений. Реализация чекеров — задачи 11, не текущий результат.
