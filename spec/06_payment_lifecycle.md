# 06. Платёжный контракт и жизненный цикл

## Стороны и классификация
OUT: sender_account_id, receiver_ec_id; IN: sender_ec_id, receiver_account_id; INT: sender_account_id, receiver_account_id. Остальные поля соответствующей пары NULL. Не допускается обе стороны внешние. OWN_ACCOUNT_TRANSFER iff INT и равные client_id, разные account_id; INTRABANK_TRANSFER iff INT и разные client_id; INTERBANK_TRANSFER iff IN/OUT и внешний банковский расчёт (банк контрагента может быть неизвестен). Наличные: IN/OUT, внешняя техническая касса/терминал в external_counterparties, payment_scenario NULL, не называть кассу другим банком. Для конверсии между своими счетами INT + OWN_ACCOUNT_TRANSFER. Не привязывать тип платежа только к direction. Зарплата — PAYMENT/REKVIZITY или INTERNAL, не P2P по умолчанию. 

## Канонические оси и допустимые пары
`tx_type`: P2P/POS/CASH_OUT/CASH_IN/PAYMENT/BUDGET/FOREIGN. `transfer_method`: SBP/CARD_TO_CARD/INTERNAL/REKVIZITY/ACQUIRING/CASH/SWIFT. `channel`: SBP_APP/APP_MOBILE/WEB/BRANCH/ATM/POS_TERMINAL/ACQUIRING_DAY/RECONCILIATION/API. Последние два сохранены как технические каналы для совместимости; не являются пользовательскими сессиями. `purpose_category`: P2P_PERSONAL/OWN_TRANSFER/SALARY/ADVANCE/PENSION/GOODS/SERVICES/UTILITIES/SUBSCRIPTION/RENT/TAX_FZL/TAX_BUSINESS/FINE/CHARITY_DONATION/CASH/ACQUIRING/FX/REFUND/FEE/INTEREST/OTHER. Назначение — экономический текст, не 1:1 к типу; допустимая категория должна соответствовать сценарию. Все значения — модельные коды.

| Метод | Типы | Каналы | Направление и лаг |
|---|---|---|---|
| SBP | P2P, PAYMENT | SBP_APP, API | IN/OUT/INT, 0 |
| CARD_TO_CARD | P2P | APP_MOBILE, WEB, ATM, API | IN/OUT/INT, 0 |
| INTERNAL | P2P, PAYMENT, FOREIGN | APP_MOBILE, WEB, BRANCH, API | INT, 0; FOREIGN только конверсия |
| REKVIZITY | PAYMENT, BUDGET | APP_MOBILE, WEB, BRANCH, API | INT 0; IN/OUT 0..3 рабочих дня; BUDGET OUT |
| ACQUIRING | POS | POS_TERMINAL, ACQUIRING_DAY | OUT 0 (внешний мерчант); IN T+1 рабочий день (наш мерчант) |
| CASH | CASH_IN, CASH_OUT | ATM, BRANCH | IN/OUT соответственно, 0 |
| SWIFT | FOREIGN | WEB, BRANCH, API | IN/OUT, 1..2 рабочих дня, value_date <= posted date |

Возврат наследует метод/тип исходного платежа, направление инвертировано, purpose_category REFUND; для базового возврата POS-OUT допускается POS-IN как возврат, не новый acquiring batch. cash_in_source обязательное при CASH_IN (CASH/ATM/BRANCH — параметры источника); cash_out_terminal_bic при CASH_OUT если известен, по BIC-REG экспорт ограничен. vo_code только при применимости валютного сценария; неподтверждённое нормативное значение не выдаётся за верное. session_id обязателен только для выбранных пользовательских сессий; технические каналы без сессии. batch_id обязателен для зарплатного реестра и расчёта acquired POS. Для конверсии receiver_amount/currency/fx_rate заполнены одновременно; receiver_amount=round(amount*fx_rate,2). В остальных случаях все три NULL. Сумма всегда положительна.

## Состояния
NEW / ACCEPTED / SUSPENDED / DECLINED / POSTED / REVERSED / PARTIALLY_REFUNDED / REFUNDED. NEW существует при создании; переходы ниже пишутся в events. Отдельного CANCELLED в базовой модели нет; отказ/отмена до исполнения — DECLINED с reason, REVERSED только после проведения.

| Переход | Условие | Влияние |
|---|---|---|
| NEW→ACCEPTED | idempotency, стороны, параметры валидны | нет проводок |
| NEW→DECLINED | причина | нет проводок |
| ACCEPTED→SUSPENDED | причина | нет проводок |
| ACCEPTED→DECLINED | причина, отмена/отказ до исполнения | нет проводок |
| ACCEPTED→POSTED | прошёл лаг и проверка баланса | документы и проводки |
| SUSPENDED→POSTED | снятие приостановки, лаг выполнен | документы и проводки |
| SUSPENDED→DECLINED | финальный отказ | нет проводок |
| POSTED→REVERSED | полный reversal по 05 | обратный документ |
| POSTED→PARTIALLY_REFUNDED | исполнен неполный возврат | новый REFUND_DOCUMENT |
| PARTIALLY_REFUNDED→PARTIALLY_REFUNDED | ещё возврат, сумма меньше оригинала | новый REFUND_DOCUMENT |
| POSTED→REFUNDED / PARTIALLY_REFUNDED→REFUNDED | суммарно возвращён весь principal | новый REFUND_DOCUMENT |

Для всех переходов монотонное время, seq без дыр, первый from_status NEW. ACCEPTED/POSTED могут быть в тот же день. NEW/ACCEPTED/SUSPENDED/DECLINED до проведения имеют posted_at/value_date NULL. В состояниях POSTED/REVERSED/PARTIALLY_REFUNDED/REFUNDED сохранена дата исходного проведения, value_date <= posted_at::date; reversal и refunds имеют своё время документа/поручения. Возвратное поручение само проходит NEW→ACCEPTED→POSTED; состояние REFUNDED — у оригинала, не возвратного поручения. Событие оригинала при каждом исполненном возврате имеет время проведения возврата. Причина обязательна для DECLINED/SUSPENDED и REVERSED. Полный reversal только после POSTED без предшествующего refund. Инициаторы: CLIENT_APP/BRANCH (запрос), BANK_AUTO (исполнение), RECONCILIATION (сторно/сверка). Все неописанные переходы запрещены. Текущий статус хранится в payments, источник проверки — events; must match. 

Распределение траекторий и расчёт событий — только 09. Доли «когда-либо проведён» не смешивать с долями финальных статусов.
