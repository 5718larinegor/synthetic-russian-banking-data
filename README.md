# Synthetic Russian Banking Data

**Техническая бета · v0.2.0-beta.3 Full**

125 776 907 строк в 23 связанных таблицах за 2024–2025 годы. PostgreSQL 16, CSV UTF-8 и Parquet.

Синтетическая история одного модельного банка для SQL, тестирования ETL и сверки денежных операций. Можно проследить, как поручение меняет статус, попадает в бухгалтерские документы и отражается в проводках, остатках и выписке. Для работы с набором не требуется подключение к банку.

> [!IMPORTANT]
> **«Жизнь» по счетам находится в разработке.** Сейчас мы проверяем техническую логику учёта. Операций на отдельного клиента пока мало, назначения обобщены, история может выглядеть однообразной. Сначала мы пересмотрим сценарии использования счетов. Затем увеличим активность клиентов и заново проверим распределения и нагрузку. Данные не предназначены для реальных операций или оценки поведения людей.

[**Скачать полную базу в GitHub Releases**](https://github.com/5718larinegor/synthetic-russian-banking-data/releases/tag/v0.2.0-beta.3)

[Импорт](docs/release.md) · [Ограничения](LIMITATIONS.md) · [План развития](ROADMAP.md) · [Результаты R2](qa-reports/full-beta/round-2.md)

| Клиенты | Счета | Платежи | События | Документы | Проводки |
|---:|---:|---:|---:|---:|---:|
| 200 000 | 455 000 | 11 200 000 | 22 469 288 | 13 623 387 | 30 158 844 |

## Готовая база

Скачайте именованный архив исходников `SRB-0.2.0-beta.3-source.zip`, `START-HERE.md`, `SHA256SUMS.txt` и **обе части одного формата** из GitHub Releases. Два ZIP Parquet вместе занимают около 2,23 ГБ, CSV — около 2,27 ГБ. Именованный архив содержит проверенную сборку. В репозитории дополнительно опубликованы ограничения, план развития и итоги повторной проверки. Конфигурация GitHub Actions в репозитории сохранена как [пример](docs/beta.yml.example). Для PostgreSQL можно выбрать CSV или Parquet. Для анализа файлов без сервера удобен Parquet. В обоих форматах сохранены все строки и ключи. Исключены [закрытые поля](docs/release.md#что-сохранено-в-публичной-проекции).

1. Сверьте SHA-256 и распакуйте два ZIP с данными в один пустой каталог.
2. Выполните [инструкцию импорта](docs/release.md) для новой БД. Генерировать платежи заново не потребуется.
3. Откройте схему `srb_public` в [DBeaver](docs/dbeaver.md) или psql. Выполните запрос ниже, чтобы проверить распределение платежей по статусам.

```sql
SELECT status, count(*) AS payments
FROM srb_public.payments
GROUP BY status
ORDER BY payments DESC;
```

| Статус | Платежей |
|---|---:|
| POSTED | 11 129 588 |
| REVERSED | 33 482 |
| PARTIALLY_REFUNDED | 17 894 |
| DECLINED | 13 440 |
| SUSPENDED | 3 360 |
| REFUNDED | 2 236 |

[Протокол Full](qa-reports/full-beta/report.md) · [Манифест файлов](qa-reports/full-beta/manifest.json) · [Ограничения модели](docs/environment.md)

## Пример на данных Full · два возврата одной покупки

Покупка 12 апреля на 19 921,11 ₽ возвращена двумя частями. 18 апреля вернулось 7 968,44 ₽, 20 апреля — оставшиеся 11 952,67 ₽. Запрос возвращает три поручения. Итоговый статус REFUNDED относится к исходному платежу. Два возврата имеют собственные идентификаторы и статус POSTED.

```sql
SELECT payment_id, related_payment_id, status, amount, posted_at
FROM srb_public.payments
WHERE payment_id = 7168044 OR related_payment_id = 7168044
ORDER BY payment_id;
```

[Другие примеры SQL](docs/sql_examples.md) · [Как устроен учёт](spec/05_accounting_model.md)

## Генерация с нуля

Для воспроизведения полного набора смотрите [запуск full](docs/usage.md#генерация-full). Готовая локальная БД генерации занимает около 24 ГиБ. Предусмотрите дополнительное место для WAL, временных файлов и выгрузки.

Далее приведён быстрый тест **demo**, в котором 5 000 клиентов, 11 374 счёта, 280 000 платежей и 753 969 проводок. Его БД занимает около 625 МиБ. Используйте отдельную пустую базу для каждого профиля.

### Windows

Установите Python 3.10, PostgreSQL 16 и добавьте `psql` и `createdb` в PATH. Нужен запущенный сервер с правом создания базы. Пример рассчитан на PowerShell 7, порт 5433 и пользователя postgres. Для другой конфигурации смотрите [инструкцию запуска](docs/usage.md). Оставьте минимум 15 ГиБ резерва сверх места для БД и экспорта.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
.\scripts\beta.ps1 -Database srb_beta_local -Port 5433 -Export
```

Скрипт создаёт отдельную БД, применяет схему, запускает генерацию и тесты. Параметр `-Export` создаёт и проверяет CSV и Parquet в `exports/out/srb_beta_local`. При повторном запуске укажите `-Resume` без `-Export`. Существующие каталоги выгрузок сохраняются.

### Linux и macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export PGHOST=127.0.0.1 PGPORT=5433 PGUSER=postgres SRB_DB=srb_beta_local
createdb -T template0 -E UTF8 "$SRB_DB" &&
psql -X -v ON_ERROR_STOP=1 -d "$SRB_DB" -f sql/schema.sql -f sql/public_projection.sql &&
python -m generator.pipeline.run --profile demo --seed 42 &&
python -m unittest tests.test_beta &&
python -m validation.check &&
python -m validation.independent_checks &&
python -m validation.checksum
```

### Проверка генератора demo

Для счёта 11196 в проверенном demo следующий запрос возвращает пять движений. Остаток меняется с 5 066 711,06 до 4 918 982,86 ₽. Временный запрос не меняет 500 сохранённых примеров.

```bash
python -m exports.statements --account 11196 --start 2024-11-16 --end 2025-01-17
```

Путь от поручения к проводкам проходит через таблицу связей. Один документ может включать несколько поручений. При агрегации учитывайте роль связи.

```sql
SELECT p.payment_id, j.doc_role, d.doc_kind, l.line_no, l.dc,
       l.amount, l.currency_code, l.gl_account_code
FROM srb_public.payments p
JOIN srb_public.accounting_doc_payments j USING (payment_id)
JOIN srb_public.accounting_docs d USING (doc_id)
JOIN srb_public.postings l USING (doc_id)
WHERE p.payment_id = 9001
ORDER BY d.doc_id, j.doc_role, l.line_no;
```

## Карта проекта

- [Структура данных](spec/04_data_dictionary.md), [учёт](spec/05_accounting_model.md), [жизненный цикл](spec/06_payment_lifecycle.md) и [целевые объёмы](spec/09_volumes.md).
- [DBeaver](docs/dbeaver.md), [SQL-примеры](docs/sql_examples.md) и [экспорт](docs/release.md).
- [Протокол испытаний demo](qa-reports/beta/report.md) и [ограничения](docs/environment.md). Спецификация 2.1.2, модель mixed, seed 42.
- [Безопасность](SECURITY.md), [MIT для кода](LICENSE) и [CC BY 4.0 для опубликованных данных](DATA-LICENSE.md).

Профили 50k и 500k в текущей версии экспериментальные. Для них требуется отдельная проверка ресурсов и качества. Совместимость с банковскими API и нормативная проверка реквизитов в бету не входят.
