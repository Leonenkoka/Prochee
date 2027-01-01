# Сметная документация · v1

Открой корень Prochee в Codex. Выбери задачу и передай данные отдельно. Не добавляй в Git документы заказчика, реальные пути, архивы, цены или отчёты по объектам. Для локальных файлов используй игнорируемую папку smeta/work/. Перед публикацией проверяй список изменений.

| Задача | Инструкция |
|---|---|
| Получить ВОР из Excel или ЛС | [estimate-vor](../.agents/skills/estimate-vor/SKILL.md) |
| Подготовить ЛС по ВОР и аналогу | [estimate-local](../.agents/skills/estimate-local/SKILL.md) |
| Экспортировать XML локальной сметы в .gge РИМ 3.01 | [estimate-gge](../.agents/skills/estimate-gge/SKILL.md) |
| Проверить ЛС в открытом модуле КПСР, разобрать и сравнить протоколы | [estimate-kpsr](../.agents/skills/estimate-kpsr/SKILL.md) |
| Сгруппировать ЛС по главам и видам работ, подготовить ОСР | [estimate-object](../.agents/skills/estimate-object/SKILL.md) |
| Подготовить сводный сметный расчёт | [estimate-summary](../.agents/skills/estimate-summary/SKILL.md) |
| Рассчитать строительный контроль для главы 10 | [estimate-construction-control](../.agents/skills/estimate-construction-control/SKILL.md) |
| Составить пояснительную записку к сметной документации | [estimate-note](../.agents/skills/estimate-note/SKILL.md) |
| Проверить комплект | [estimate-audit](../.agents/skills/estimate-audit/SKILL.md) |
| Разделить ЛС, собрать смету контракта и подготовить график финансирования | [estimate-contract](../.agents/skills/estimate-contract/SKILL.md) |
| Составить или проверить сметы на изыскания, П и РД в СМ1, сверить со ССР | [estimate-pir](../.agents/skills/estimate-pir/SKILL.md) |
| Получить или проверить сплит-форму для ЛС | [estimate-split-form](../.agents/skills/estimate-split-form/SKILL.md) |

При составлении и проверке ресурсно-индексных смет подключай estimate-split-form для подбора ценовой зоны, периода и редакции. В рабочем каталоге LS_index нормативные материалы, включая сплит-формы, хранятся в FSNB, а проекты и инженерный опыт в DataBase.

## Порядок работы в SmetaAI

1. Составь ВОР и ЛС в XML по заданию. Перед подбором работ ЛС и укрупнением в СК обязателен [поиск по базе SmetaAI](../.agents/skills/estimate-local/references/analogues.md). Для ЛС используй estimate-local, действующие карточки составления и свод проектных расходов. Числовой расход ФСНБ имеет приоритет.
2. Передай готовый XML в [единый цикл проверки estimate-audit](../.agents/skills/estimate-audit/references/ls-checks.md). Три локальные проверки дополняет этап 4 в КПСР для согласованных к передаче файлов. Программы находятся в общей рабочей папке. При запросе только на проверку начинай с этого шага.
3. При разрешённой доработке верни подтверждённые замечания в estimate-local и проверь новую версию. При запросе только на проверку выдай протокол.
4. По заданию используй проверенную ЛС для укрупнения в СК либо экспорта в ГГЭ. Самостоятельная конвертация готового XML не запускает цикл заново.
5. Для сводной документации выполни estimate-object, затем estimate-summary с обязательным расчётом estimate-construction-control для каждого объекта, затем estimate-note. Одиночная ЛС в своей группе попадает прямо в ССР. При отсутствии оснований для начисления контроля сохрани вывод о применимости. В этой ветке СК означает строительный контроль. Смету контракта ведёт estimate-contract.

[Порядок тестового запуска и границы расчёта на XML по шаблону](../.agents/skills/estimate-summary/references/input.md).

Правила и результаты конкретных объектов не публикуй.

## Пример первого задания

> Используй $estimate-audit. Проверь комплект из smeta/work/input.zip без правок. Отдельно покажи неверные номера, недоступные цели и непроверенные условия.

## Что уже работает

ВОР и ЛС пока описаны инструкциями для модели. Скрипт `estimate-audit` проверяет ссылки из Quantity/CalcRows/Item в двух типах Document. Сравнение по имени без пути и расширения не проверяет работоспособность абсолютного пути на ПК. Скрипт не находит позиции, у которых оба атрибута связи отсутствуют. Не загружай отчёты в Git.

Запуск из корня с Python 3.9+ без внешних зависимостей:

```sh
python3 -B -m unittest discover -s .agents/skills/estimate-audit/scripts
python3 .agents/skills/estimate-audit/scripts/links.py smeta/work/input.zip
```

### Смета контракта и ПИР

Для сметы контракта `check.py` сопоставляет исходные и разделённые ЛС с позициями СК. Для ПИР `pir.py` проверяет XML, собирает черновик по подтверждённому шаблону и сверяет группы затрат. Требуется Python 3.10+ для ПИР. [Параметры и примеры](../.agents/skills/estimate-pir/references/cli.md).

```sh
python3 -B .agents/skills/estimate-contract/scripts/check.py --help
python3 -B .agents/skills/estimate-pir/scripts/pir.py --help
```

### Экспорт ЛС в ГГЭ

[estimate-gge](../.agents/skills/estimate-gge/SKILL.md) формирует Construction 3.01 из готового Document для ограниченного набора дорожных работ. Нужны Python 3.10+ и локальный JSON с подтверждёнными реквизитами. По возможности передай ВОР и эталонную выгрузку той же ЛС для сверки. Проверка XSD выполняется отдельно в PowerShell.

```sh
python3 -B .agents/skills/estimate-gge/scripts/export_gge.py --help
python3 -B -m unittest discover -s .agents/skills/estimate-gge/scripts
```

Для подтверждённых пересчётов объёмов и долей материала в ГГЭ используй `--allocations` по инструкции экспортёра. Для обычной конвертации достаточно готового XML и реквизитов.

## Проверка КПСР

[estimate-kpsr](../.agents/skills/estimate-kpsr/SKILL.md) описывает четвёртый этап проверки ЛС, включая проверку соответствия ФСНБ и исправление замечаний. Загружай согласованные файлы на сайт только по поручению пользователя. Протоколы Excel можно сравнить локально с Python 3.10+ и openpyxl.

```sh
python3 -B .agents/skills/estimate-kpsr/scripts/protocol.py --help
python3 -B -m unittest discover -s .agents/skills/estimate-kpsr/scripts
```

## Границы форматов

Для обмена с ГРАНД-Сметой сохраняй Document по проверенному примеру. Для Construction подбирай XSD по фактической версии экспорта. Изученные версии: QuantityTakeoff, LocalEstimateResourceIndexMethod, ObjectEstimate и SummaryEstimate 3.01, MarketAnalysis 4.02 (XSD 1.1), ExplanatoryNoteEstimate 4.01. Схемы и нормативная база в поставку не входят.

## Следующая итерация

Добавь отчёт покрытия ВОР активными позициями ЛС. Раздели потерянную связь, отсутствующий исходник и обоснованное объединение. Затем реализуй сверку физических объёмов с KUnit и точностью. Протестируй 16 шт / 100 = 0,16 и 15,309 + 15,309 = 30,618. Добавляй синтетический тест на каждую исправленную ошибку. Параметры доставки и приоритет Excel храни на уровне объекта.
