"""Найденные ошибки и улучшения. Каждая находка воспроизводится сама: вызовы создают проект, повторяют сбой и показывают признак."""

from __future__ import annotations

from typing import Any, NamedTuple

URL = "https://github.com/DitriXNew/EDT-MCP/issues/"
P = {"projectName": "Repro"}
SRC = "mcp/bundles/com.ditrix.edt.mcp.server/src/com/ditrix/edt/mcp/server/"


class Call(NamedTuple):
    tool: str
    args: dict[str, Any]
    bad: str | None = None   # признак ошибки в ответе; None — вызов для сравнения
    note: str = ""
    cut: int = 700


class F(NamedTuple):
    id: str
    title: str
    area: str                  # пункт списка Area в форме issue
    setup: list[dict]          # подготовка: вызовы без вывода
    calls: list[Call]
    text: str
    expected: str
    checked: str               # что проверено: код и поведение
    fix: str
    cases: str                 # случаи, которые должно покрыть исправление
    checks: list[str]
    sev: str = "средняя"
    risk: str = "none of these"
    repeat: dict[str, Any] | None = None  # случайный сбой: шаги повторяются, пока не появится признак
    files: dict[str, str] = {}
    related: str = ""


def do(tool: str, **args: Any) -> dict:
    return {"tool": tool, "arguments": {**P, **args}, "quiet": True}


def new(*steps: dict) -> list[dict]:
    """Пустая конфигурация Repro и объекты в ней."""
    return [{"tool": "create_project", "arguments": {"projectKind": "configuration", "name": "Repro", **P, "waitSeconds": 45}, "quiet": True}, {"ready": "Repro"}, *steps, {"ready": "Repro"}]


def obj(fqn: str, **more: Any) -> dict:
    return do("create_metadata", fqn=fqn, **more)


def code(name: str, text: str, kind: str = "") -> list[dict]:
    fqn = name if "." in name else f"CommonModule.{name}"
    return [*([obj(fqn)] if fqn.startswith("CommonModule.") else []), do("write_module_source", fqn=fqn, **({"moduleType": kind} if kind else {}), mode="create", source=text, awaitMarkers=False)]


def ref(fqn: str, kind: str, name: str) -> dict:
    return do("modify_metadata", fqn=fqn, properties=[{"name": "type", "value": {"types": [{"kind": kind, "ref": name}]}}])


PRICES = "Функция Пересчитать() Экспорт\n\tВозврат 1;\nКонецФункции\n"
USES = "Процедура Прямо() Экспорт\n\tЦены.Пересчитать();\nКонецПроцедуры\n\nПроцедура Ещё() Экспорт\n\tЦены.Пересчитать();\nКонецПроцедуры\n"
DUMP = '''<?xml version="1.0" encoding="UTF-8"?>
<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" version="2.4">
<Configuration uuid="f0258b66-8568-4c11-3bad-94d91b8fa02a"><InternalInfo/><Properties><Name>Demo</Name><Synonym/><Comment/><ScriptVariant>Russian</ScriptVariant><CompatibilityMode>Version8_3_10</CompatibilityMode></Properties><ChildObjects/></Configuration>
</MetaDataObject>
'''

ERRORS = [
    F("E01", "rename_metadata_object: сообщает об успехе, а вызовы в коде остаются со старым именем", "bsl (modules and code navigation and code search)",
      new(*code("Цены", PRICES), obj("Catalog.Договоры"), *code("Запуск", USES + "\nПроцедура Договор() Экспорт\n\tА = Справочники.Договоры.ПустаяСсылка();\nКонецПроцедуры\n"), {"sleep": 3}), [],
      "Если переименовать общий модуль сразу после другой правки, инструмент иногда отвечает `Rename Completed`, `errors: 0`, а вызовы в модулях остаются со старым именем. Модуль после этого не компилируется. Если первое переименование вызвано с `awaitMarkers: false`, сбой появлялся в каждом прогоне, с первой по третью попытку. С ожиданием по умолчанию — изредка: 2 случая из 19 на 2.33.0 и 1 из 20 на master.\n\nВ том же ответе есть признак беды: раздел Validation показывает новые ошибки `undefined-variable` со старым именем. Но заголовок и `errors: 0` говорят об успехе, и агент пойдёт дальше.",
      "Вызовы переписаны. Если EDT ещё не пересчитала индекс — отказ «повторите» или ответ, где сказано, что переименование неполное.",
      f"По комментарию сопровождающего в закрытом #1372, запись модуля в индексе кода обновляется, только когда EDT проверит этот модуль. Первое переименование переписывает модуль, второе спрашивает индекс раньше проверки и этого модуля не видит. `{SRC}tools/rename/RenamePreflight.java:44` ждёт `BuildUtils.awaitWorkspaceBuild` и готовность модели, но не проверку модулей, переписанных предыдущей правкой.",
      "Перед поиском ссылок проверять модули, которые изменила предыдущая правка, или искать имя ещё и по тексту. После переименования искать старое имя в новых маркерах `undefined-variable`: если они появились в модулях, которые вызывали объект, повторить поиск ссылок или вернуть ошибку.",
      "- переименование сразу после `rename_metadata_object`, `create_metadata`, `write_module_source`\n- переименование в спокойном проекте: как сейчас\n- модуль с параметром-тёзкой: имя параметра не меняется",
      ["rename.race", "rename.общий модуль", "rename.errors"], "критическая", "cascade (makes wide edits across the configuration)",
      repeat={"repeat": 25, "A": "Цены", "B": "Прайс", "C": "Договоры", "D": "Соглашения", "until": r"\t{A}\.Пересчитать", "steps": [
          {"tool": "rename_metadata_object", "arguments": {**P, "objectFqn": "Catalog.{C}", "newName": "{D}", "confirm": True, "awaitMarkers": False}}, {"tool": "rename_metadata_object", "arguments": {**P, "objectFqn": "CommonModule.{A}", "newName": "{B}", "confirm": True}}, {"tool": "read_module_source", "arguments": {**P, "fqn": "CommonModule.Запуск"}}]},
      related="#1372, закрыт: `find_references` не видит вызов сразу после переименования. Здесь от того же отставания портится код."),
    F("E02", "apply_quick_fix: отвечает Applied, но модуль не меняется", "bsl (modules and code navigation and code search)",
      new(obj("CommonCommand.Проба"), *code("CommonCommand.Проба", "Процедура Лишний() Экспорт\nКонецПроцедуры\n", "CommandModule"), {"sleep": 6}),
      [Call("get_project_errors", {**P, "checkId": "export-method-in-command-form-module"}, None, "замечание есть, Fix registered: yes"), Call("apply_quick_fix", {**P, "checkId": "export-method-in-command-form-module", "fqn": "CommonCommand.Проба", "moduleType": "CommandModule", "line": 1}, r'"success": true', "сообщает об успехе"),
       Call("read_module_source", {**P, "fqn": "CommonCommand.Проба"}, r"Лишний\(\) Экспорт", "слово «Экспорт» на месте")],
      "Исправление «Remove Export keyword» выполняется без ошибки: `success: true`, `Applied quick-fix`. Ни файл `CommandModule.bsl`, ни ответ `read_module_source` не меняются, через несколько секунд тоже. То же с модулем формы и командой справочника.\n\nЭто единственное неинтерактивное исправление среди замечаний моей конфигурации, остальные инструмент честно отвергает как интерактивные.",
      "Слово «Экспорт» убрано из файла. Если исправление ничего не записало — ошибка, а не `Applied`.",
      f"`{SRC}tools/impl/ApplyQuickFixTool.java`, `applyFix`: успех ставится сразу после `fixManager.executeFix`, результат не проверяется. Тест `test_never_reports_success_without_actually_changing_anything` запрещает ровно это, но в тестовом расширении все исправления интерактивные, поэтому он до этой ветки не доходит.",
      "Сохранять документ, который изменило исправление, и сравнивать текст модуля до и после. Если он тот же — отвечать ошибкой.",
      "- `export-method-in-command-form-module` в модуле команды и в модуле формы\n- исправление, которое ничего не меняет: ошибка\n- интерактивные исправления: отказ, как сейчас", ["fix.apply"], "высокая"),
    F("E03", "find_references: сразу после правки модуля старое число ссылок выдано за полное", "bsl (modules and code navigation and code search)",
      new(*code("Цены", PRICES), *code("Запуск", USES), {"sleep": 3}), [],
      "После записи модуля EDT ещё несколько десятых секунды обновляет индекс ссылок. `find_references` в это время отвечает `Total references found: N` со старым числом и без пометки `Scan incomplete`. На большой конфигурации пересчёт дольше, и ошибка вероятнее. Агент решит, что нового вызова нет, и, например, удалит метод.",
      "Новое число либо `Scan incomplete` с советом повторить: справка обещает такую пометку, когда индекс ещё не готов.",
      f"`{SRC}tools/impl/FindReferencesTool.java:69` ждёт `ProjectStateChecker.awaitSearchScopeReady`, то есть готовность модели проекта. Фоновую сборку Eclipse, которая обновляет индекс кода, он не ждёт, в отличие от переименования (`RenamePreflight.java:44`).",
      "Перед поиском дождаться `BuildUtils.awaitWorkspaceBuild` в пределах тех же 10 секунд, а если не успели — добавить `Scan incomplete`.",
      "- вопрос сразу после `write_module_source`\n- вопрос сразу после правки файла на диске\n- спокойный проект: без задержки", ["fresh.find_references"], "высокая",
      repeat={"repeat": 30, "line": [9, 3], "until": r"\A(?![\s\S]*ncomplete)(?![\s\S]*Line {line}\b)[\s\S]*Total references found", "steps": [
          {"tool": "write_module_source", "arguments": {**P, "fqn": "CommonModule.Запуск", "mode": "append", "source": "Процедура Новая{n}() Экспорт\n\tЦены.Пересчитать();\nКонецПроцедуры", "awaitMarkers": False}},
          {"tool": "find_references", "arguments": {**P, "objectFqn": "CommonModule.Цены"}}]}, related="#1372, закрыт: то же после переименования."),
    F("E04", "get_outgoing_structures: в method — метод, где стоит вызов, а вызванный метод не назван", "bsl (modules and code navigation and code search)",
      new(*code("Обмен", "Процедура Передать(Данные) Экспорт\nКонецПроцедуры\n"), *code("Запуск", "Процедура Отправить() Экспорт\n\tДанные = Новый Структура;\n\tДанные.Вставить(\"Сумма\", 1);\n\tОбмен.Передать(Данные);\nКонецПроцедуры\n")),
      [Call("get_outgoing_structures", {**P, "fqn": "CommonModule.Запуск"}, r'"qualifier": "Обмен", "method": "Отправить"', "вызван Обмен.Передать, метода Обмен.Отправить нет")],
      "Инструмент отвечает на вопрос «какие ключи переданы в чужой метод», но сам метод не называет. Запись `qualifier: Обмен, method: Отправить` читается как вызов `Обмен.Отправить`, а такого метода нет: `Отправить` — это процедура, где стоит вызов. Чтобы узнать получателя, приходится читать строку модуля.\n\nЕщё в ответ попадают вызовы, где аргумент вовсе не структура, с пустым `keys`.",
      "Вызванный метод в отдельном поле, например `calledMethod: Передать`, и понятное имя у поля с охватывающим методом.",
      f"`{SRC}tools/impl/GetOutgoingStructuresTool.java:408`: в `method` пишется имя охватывающего метода. Комментарий в коде это говорит, справка инструмента — нет: в её примере `qualifier` и `method` стоят рядом как адрес вызова.",
      "Добавить `calledMethod` из `inv.getMethodAccess()`, а в справке объяснить `method`.", "- вызов `Модуль.Метод(Структура)`\n- два вызова разных методов одного модуля из одной процедуры\n- аргумент — не структура", ["structures.target"]),
    F("E05", "set_breakpoint: ставит точку на строку, которой нет в модуле", "launch-debug (launch and debugging and tests)",
      new(*code("Цены", PRICES)), [Call("set_breakpoint", {**P, "fqn": "CommonModule.Цены", "lineNumber": 999}, r'"action": "created"', "в модуле три строки"), Call("list_breakpoints", P, r'"lineNumber": 999', "точка в списке")],
      "В модуле три строки, а точка на строке 999 создана. Остановки на ней не будет, и агент станет ждать её в `wait_for_break`. Для пустой строки инструмент ведёт себя верно: отказывает и называет ближайшую подходящую.", "Отказ с числом строк модуля.",
      f"`{SRC}tools/impl/SetBreakpointTool.java`: строка без оператора отвергается, если EDT находит подходящую ниже. За концом модуля искать нечего, и проверка пропускает номер.", "Сравнивать `lineNumber` с числом строк до создания точки.",
      "- строка больше числа строк модуля\n- последняя строка модуля\n- пустая строка: отказ с подсказкой, как сейчас", ["bp.beyond"]),
    F("E06", "modify_metadata: масштаб формы scale нельзя задать никаким значением", "forms",
      new(obj("CommonForm.Проба")), [Call("modify_metadata", {**P, "fqn": "CommonForm.Проба", "properties": [{"name": "scale", "value": 90}]}, "java.lang.Double", "число"), Call("modify_metadata", {**P, "fqn": "CommonForm.Проба", "properties": [{"name": "scale", "value": "90"}]}, "java.lang.Double", "строка")],
      "`get_metadata_details` с `assignable: true` называет `scale` изменяемым свойством типа STRING. Запись отвергает и число, и строку, и дробь: `The value of type 'class java.lang.String' must be of type 'class java.lang.Double'`. В журнал EDT попадает `ClassCastException`.",
      "Масштаб записан, а в списке изменяемых свойств у него числовой тип.", f"`{SRC}utils/MetadataPlanWrite.java:84`, `applyScalar`: свойство модели имеет тип `Double`, а значение остаётся строкой.", "Приводить значение к `Double` для свойств типа `EDouble` и показывать их как число.",
      "- целое и дробное число\n- нечисловая строка: понятный отказ", ["set.*.scale", "contract.crash.modify_metadata", "log.ClassCastException.MetadataPlanWrite.applyScalar"]),
    F("E07", "get_metadata_details assignable: ссылки в Current — голые имена, отправить их обратно нельзя", "metadata (objects and properties and synonyms)",
      new(obj("AccumulationRegister.Товары"), obj("AccountingRegister.Основной"), obj("ChartOfAccounts.Основной"), obj("Document.Заказ"), do("modify_metadata", fqn="Document.Заказ", content=[{"metadata": "AccumulationRegister.Товары"}, {"metadata": "AccountingRegister.Основной"}])),
      [Call("get_metadata_details", {**P, "objectFqns": ["Document.Заказ"], "assignable": True}, r"\| registerRecords \| MANY_REFERENCE \| [^|.]*\|", "registerRecords без вида объекта", 2600), Call("modify_metadata", {**P, "fqn": "Document.Заказ", "properties": [{"name": "registerRecords", "value": ["Товары", "Основной"]}]}, r"\A\[isError\]", "те же имена обратно")],
      "У свойств-ссылок (`registerRecords`, `basedOn`, `chartOfAccounts`, `task`, `location`, `content` и других) в колонке Current стоит одно имя: `Товары, Основной`. По нему не понять, регистр это или план счетов, и `modify_metadata` такое имя не принимает. Справка обещает обратное: «the Current cell itself stays the value to send back». Полный режим (`full: true`) показывает те же ссылки с видом.",
      "`AccumulationRegister.Товары, AccountingRegister.Основной` или массив JSON, как у `inputByString`.", "Поведение проверено на 15 свойствах семи видов объектов. На master исправлена только ссылка на макет (`Report.mainDataCompositionSchema`).", "Печатать ссылки тем же кодом, что в полном режиме, а списки — массивом JSON.",
      "- одиночная ссылка: `chartOfAccounts`, `location`\n- список: `registerRecords`, `basedOn`, `content`\n- два объекта разных видов с одним именем", ["current.*"]),
    F("E08", "get_metadata_objects: ObjectModule и ManagerModule — Yes у объектов без единого модуля", "metadata (objects and properties and synonyms)",
      new(obj("Catalog.Склады")), [Call("get_metadata_objects", {**P, "metadataType": "Catalog"}, r"\| Склады \|.*\| Yes \| Yes \|", "оба признака Yes"), Call("list_modules", {**P, "fqn": "Catalog.Склады"}, r"\*\*Total:\*\* 0", "модулей нет")],
      "Справочник только что создан, модулей у него нет: `list_modules` показывает ноль. А в списке объектов в обеих колонках Yes. По справке Yes значит «the object owns a body module». Агент пойдёт читать модуль и получит отказ «has no source file yet». В эталонной конфигурации так у 24 объектов.",
      "`-`, пока файла модуля нет, либо отдельное значение вроде `empty`.", "Признак, судя по всему, берётся из модели, где ссылка на модуль есть всегда, а не по файлу.", "Проверять, что файл модуля существует, как это делает `list_modules`.",
      "- объект без модулей\n- объект только с модулем менеджера\n- заимствованный объект расширения", ["flag.*"], "низкая", related="#1591: там та же колонка у заимствованного справочника расширения. Здесь общий случай, расширение не нужно."),
    F("E09", "list_breakpoints, list_configurations, get_platform_documentation: опечатка в projectName не замечена", "project (projects and import and export and builds)",
      [], [Call("list_breakpoints", {"projectName": "NoSuchProject"}, r'"count": 0'), Call("list_configurations", {"projectName": "NoSuchProject"}, r'"count": 0'), Call("get_platform_documentation", {"projectName": "NoSuchProject", "typeName": "Array"}, r"# Array", "", 300)],
      "Проекта `NoSuchProject` нет. Два инструмента отвечают «ничего не найдено», третий молча берёт справку версии по умолчанию, хотя `projectName` передают именно ради версии платформы. Остальные инструменты в этом случае отвечают `Project not found`.", "`Project not found: NoSuchProject`, как у остальных.",
      "Поведение проверено вызовами у всех инструментов, где есть `projectName`: молчат только эти три.", "Проверять имя проекта до выполнения, если оно передано.", "- неизвестный проект\n- закрытый проект\n- параметр не передан: как сейчас", ["project.list_breakpoints", "project.list_configurations", "project.get_platform_documentation"]),
    F("E10", "get_form_layout_snapshot: отказ приходит без isError", "protocol (MCP transport and wire contract)",
      new(obj("CommonForm.Проба")), [Call("get_form_layout_snapshot", {**P, "fqn": "CommonForm.НетТакой"}, r"\Asuccess: false", "признака isError нет")],
      "Любой отказ инструмента — это текст `success: false`, а `isError` не выставлен. Клиент считает вызов успешным. `docs/output-formats.md` обещает `isError: true` независимо от формата ответа.", "`isError: true`.",
      "Причина записана в самом проекте: `tests/e2e/tools/test_get_form_layout_snapshot.py` отмечает это как `AUDIT (major)`, ответ типа TEXT не проходит разбор ошибок. Отдельного issue я не нашёл.", "Возвращать отказ через `ToolResult.error(...).toJson()`, как остальные инструменты.",
      "- неизвестная форма\n- неизвестный проект\n- неизвестный элемент в `showElement`", ["flag.layout", "project.get_form_layout_snapshot", "unknown.get_form_layout_snapshot.fqn"]),
    F("E11", "import_configuration_from_xml: нет поддержки нужной версии платформы — ответ «monitor is null»", "project (projects and import and export and builds)",
      [], [Call("import_configuration_from_xml", {"importPath": "scan/dump", "projectName": "Repro", "waitSeconds": 45}, r"monitor. is null|Cannot invoke", "формат 2.4 — это платформа 8.3.11")],
      "Если `platformVersion` не передан, версия берётся из формата выгрузки. Когда поддержка этой версии не установлена в EDT, вызов падает: `Cannot invoke \"...IProgressMonitor.done()\" because \"monitor\" is null`, и вдобавок ставится `mutationOutcomeUnknown`. По такому ответу не понять, что нужно установить поддержку нужной версии или передать `platformVersion`.\n\nСам сбой внутри EDT: она пытается доустановить поддержку и передаёт пустой монитор.",
      "Отказ до импорта: версия 8.3.11 не поддержана, вот список установленных. Для явного `platformVersion` такой отказ уже есть.", "По стеку: `ImportConfigurationFilesApi.installPlatformSupport` → `ProfileChangeOperation.resolveModal(null)`. Проверено на EDT 2027.1, где стоит только поддержка 8.5.1, на форматах 2.4, 2.9, 2.13, 2.16 и 2.17.", "Определять версию по формату выгрузки до вызова EDT и проверять её тем же кодом, что и явный `platformVersion`.",
      "- выгрузка с неподдержанным форматом без `platformVersion`\n- та же выгрузка с поддержанным `platformVersion`: импорт идёт", ["import.format", "import.platform", "contract.crash.import_configuration_from_xml", "log.NullPointerException.ProjectLocation.importXml"], files={"dump/Configuration.xml": DUMP}),
    F("E12", "get_check_description: серьёзность и тип в описании не те, что действуют в EDT", "metadata (objects and properties and synonyms)",
      new(), [Call("project_checks", {**P, "action": "list", "checkIds": ["common-module-type"]}, r'"defaultSeverity": "BLOCKER"', "в EDT — BLOCKER", 420), Call("get_check_description", {**P, "checkId": "common-module-type"}, r"\*\*Severity\*\* \| `MAJOR`", "в описании — MAJOR", 520)],
      "Описания лежат в плагине и отстали от EDT. Из 35 описаний у семи другая серьёзность, у двенадцати другой тип, всего 14 проверок: `common-module-type` (MAJOR против BLOCKER), `invocation-form-event-handler` (MAJOR против TRIVIAL), `form-module-missing-pragma` (CODE_STYLE против ERROR) и другие.",
      "Серьёзность и тип из настроек проекта, а не из текста.", "Сверены все проверки из `project_checks` с описаниями из `get_check_description`. Полный список печатает сканер: причина «Описание проверки спорит с настройками самой EDT».", "Подставлять строки Severity и Type из реестра проверок при ответе или убрать их из файлов.",
      "- проверка с изменённой в проекте серьёзностью\n- вызов без `projectName`: значение по умолчанию", ["check.*"], "низкая"),
    F("E13", "validate_query: фигурные скобки СКД приняты в обычном запросе", "query-dcs (queries and data composition schemas)",
      new(obj("Catalog.Товары")), [Call("validate_query", {**P, "queryText": "ВЫБРАТЬ Т.Ссылка ИЗ Справочник.Товары КАК Т {ГДЕ Т.Код КАК Код}"}, r'"valid": true', "dcsMode не передан")],
      "Справка говорит, что `{...}` разрешает только `dcsMode: true`, а обычный запрос с ними будет отвергнут. На деле ответ `valid: true` и без него. Запрос для объекта `Запрос` проверку проходит, хотя рассчитан только на СКД.", "`valid: false` с местом скобки или предупреждение, что это синтаксис СКД.",
      "Проверка EDT разбирает оба диалекта одинаково, `dcsMode` на вердикт для скобок не влияет. На настоящей базе такой запрос я не выполнял.", "Без `dcsMode` искать `{` вне строк и комментариев и добавлять замечание. Либо поправить справку.", "- скобки в строке или комментарии запроса: не замечание\n- `dcsMode: true`: принимается", ["query.braces"], "низкая"),
    F("E14", "get_metadata_details assignable: заявлены id и templateType, которые modify_metadata не принимает", "metadata (objects and properties and synonyms)",
      new(obj("CommonTemplate.Макет"), obj("CommonForm.Проба"), obj("CommonForm.Проба.Group.Шапка")),
      [Call("get_metadata_details", {**P, "objectFqns": ["CommonTemplate.Макет"], "assignable": True}, r"templateType.*AddIn", "AddIn среди допустимых", 1300), Call("modify_metadata", {**P, "fqn": "CommonTemplate.Макет", "properties": [{"name": "templateType", "value": "AddIn"}]}, r"Unsupported templateType", "отказ"),
       Call("get_metadata_details", {**P, "objectFqns": ["CommonForm.Проба.Group.Шапка"], "assignable": True}, r"\| id \| INTEGER", "id среди изменяемых", 700), Call("modify_metadata", {**P, "fqn": "CommonForm.Проба.Group.Шапка", "properties": [{"name": "id", "value": 77}]}, r"cannot be set", "отказ")],
      "Справка обещает: `assignable: true` показывает «exactly what modify_metadata can set». Два расхождения: `id` элемента формы отвергается всегда, а у `templateType` в допустимых значениях стоят AddIn, BinaryData и другие, хотя принимаются только три.", "`id` не показан или помечен как только для чтения, у `templateType` — три значения.",
      "Каждое заявленное свойство 60 узлов записано и прочитано обратно. Отвергнуты только `id`, `scale` (отдельный issue) и значения `templateType`.", "Убрать `id` из таблицы, а допустимые значения `templateType` брать из того же списка, что и проверка при записи.", "- элемент формы, реквизит формы\n- общий макет и макет объекта", ["assignable.id", "set.template.type"], "низкая"),
    F("E15", "list_projects format, get_platform_documentation language: неверное значение принято молча", "protocol (MCP transport and wire contract)",
      [], [Call("list_projects", {"format": "jsn"}, r"## Workspace Projects", "вместо JSON — таблица", 200), Call("get_platform_documentation", {"typeName": "Array", "language": "rus"}, r"# Array", "ответ по-английски", 200)],
      "В схеме у обоих параметров `enum`, но опечатка проходит: ответ приходит в формате по умолчанию, без пометки. Клиент, который ждёт JSON, получит таблицу. У остальных параметров с `enum` неверное значение отвергается с перечнем допустимых. `responseFormat` сюда не входит: его поведение описано в справке.", "Отказ с перечнем допустимых значений.",
      "Неверное значение отправлено в каждый параметр с `enum` у 53 читающих инструментов.", "Проверять значение по схеме до выполнения, как у остальных.", "- опечатка\n- другой регистр: `JSON`\n- пустая строка", ["typo.list_projects.format", "typo.get_platform_documentation.language"], "низкая", related="#1589: другие инструменты проекта молча принимают область, которую не могут выполнить."),
    F("E16", "get_metadata_details full: таблицы внешнего источника показаны без владельца", "metadata (objects and properties and synonyms)",
      new(obj("ExternalDataSource.Склад"), obj("ExternalDataSource.Склад.Table.Товары")), [Call("get_metadata_details", {**P, "objectFqns": ["ExternalDataSource.Склад"], "full": True}, r"\| Tables \| Table\.Товары", "адрес Table.Товары", 700), Call("get_metadata_details", {**P, "objectFqns": ["Table.Товары"]}, r"ERROR", "по этому адресу объекта нет")],
      "В полной карточке источника таблица названа `Table.Товары`. По такому адресу она не читается, нужен `ExternalDataSource.Склад.Table.Товары`. На master так же исправлена ссылка в критерии отбора, а здесь осталась.", "Полный адрес таблицы.",
      "Проверены ссылки в полных карточках всех видов объектов. На 2.33.0 так же терял владельца состав критерия отбора (`DocumentAttribute.Контрагент`), на master это исправлено.", "Печатать таблицы и кубы полным адресом, как это сделано для критерия отбора.", "- таблица, куб, таблица измерения", ["address.*"], "низкая", related="#1590: владелец теряется у состава функциональной опции."),
    F("E17", "modify_metadata: свойства, которые ссылаются на реквизит, измерение или ресурс, задать нельзя", "metadata (objects and properties and synonyms)",
      new(obj("Document.Оплата"), obj("Document.Оплата.Attribute.Сумма"), obj("DocumentJournal.Продажи"), obj("DocumentJournal.Продажи.Column.Сумма"), obj("Task.Задача"), obj("Task.Задача.AddressingAttribute.Исполнитель")),
      [Call("get_metadata_details", {**P, "objectFqns": ["DocumentJournal.Продажи.Column.Сумма"], "assignable": True}, r"\| references \| MANY_REFERENCE \|[^|]*\| DocumentAttribute", "references можно задать, цель — реквизит документа", 1000),
       Call("modify_metadata", {**P, "fqn": "DocumentJournal.Продажи.Column.Сумма", "properties": [{"name": "references", "value": ["Document.Оплата.Attribute.Сумма"]}]}, r"must be a top-level object", "реквизит документа"),
       Call("modify_metadata", {**P, "fqn": "DocumentJournal.Продажи.Column.Сумма", "properties": [{"name": "references", "value": ["Document.Оплата"]}]}, r"requires a DocumentAttribute", "объект верхнего уровня"),
       Call("modify_metadata", {**P, "fqn": "Task.Задача", "properties": [{"name": "mainAddressingAttribute", "value": "Task.Задача.AddressingAttribute.Исполнитель"}]}, r"must be a top-level object", "то же у задачи")],
      "Два отказа противоречат друг другу: на реквизит инструмент отвечает «must be a top-level object», на документ — «requires a DocumentAttribute». Подходящего значения не существует, хотя `assignable: true` называет свойство изменяемым.\n\nТаких свойств четыре: `references` у графы журнала документов, `mainAddressingAttribute` у задачи, `scheduleValue` и `scheduleDate` у регистра расчёта. Созданная инструментом графа журнала остаётся пустой. Увидеть её источник тоже негде: полная карточка журнала показывает в графе прочерк.",
      "Ссылка на реквизит, измерение, ресурс или реквизит адресации записана.", f"`{SRC}utils/MetadataReferenceCheckPreparation.java`, `validateReferenceTarget`: подчинённые узлы пропускаются только для форм, макетов, полей таблиц внешнего источника и состава функциональной опции. Остальные отвергает проверка `bmIsTop()`.",
      "Пропускать узел, если его класс подходит к типу свойства: следующая проверка, `referenceTypeError`, это уже делает. И показать `references` в таблице граф.", "- графа журнала с реквизитами двух документов\n- `scheduleValue` и `scheduleDate`: ресурс и измерение регистра сведений\n- объект не того вида: отказ с названием нужного\n- формы, макеты и поля внешнего источника: как сейчас", ["set.member.*", "card.journal.references"], "высокая", related="#1582, закрыт: та же проверка мешала составу функциональной опции, для неё добавлено исключение."),
]
IMPROVEMENTS = [
    F("U01", "get_metadata_details: карточка по умолчанию у девяти видов — только имя и синоним", "metadata (objects and properties and synonyms)",
      new(obj("Catalog.Товары"), obj("FilterCriterion.Отбор"), obj("Sequence.Партии"), obj("WSReference.Курсы"), obj("ExternalDataSource.Склад"), obj("ExternalDataSource.Склад.Table.Товары"), obj("CommonTemplate.Макет")),
      [Call("get_metadata_details", {**P, "objectFqns": ["ExternalDataSource.Склад", "CommonTemplate.Макет"]}, r"\A(?![\s\S]*(?:Table|full|SpreadsheetDocument))[\s\S]*Склад", "ни таблиц, ни вида макета", 1100)],
      "У внешнего источника не видно таблиц, у макета — его вида, у критерия отбора и функциональной опции — состава, у журнала — документов, у последовательности — документов и регистров, у WS-ссылки — адреса. Подсказки, что всё это есть в `full: true`, тоже нет. Агент решит, что смотреть больше нечего.", "Одна-две главные строки для каждого из этих видов или строка «ещё N свойств: `full: true`».",
      "Проверены карточки всех 46 видов. Бедны девять: CommonCommand, CommonTemplate, DocumentJournal, ExternalDataSource, FilterCriterion, FunctionalOption, FunctionalOptionsParameter, Sequence, WSReference.", "Добавить главное свойство вида, как сделано для подписки на событие и регламентного задания.", "- каждый из девяти видов\n- вид, у которого показано всё: без лишней строки", ["basic.*"], related="#1590 называет функциональную опцию. Здесь остальные восемь видов."),
    F("U02", "apply_metadata_changes: проверять вид объекта во всех шагах до первой записи", "metadata (objects and properties and synonyms)",
      new(), [Call("apply_metadata_changes", {**P, "operations": [{"action": "create", "fqn": "Catalog.Первый"}, {"action": "create", "fqn": "Catalogue.Второй"}], "confirm": True}, r"steps \[0\] applied", "первый шаг уже записан", 520)],
      "В описании сказано: «The whole batch is checked first». Опечатка в виде объекта (`Catalogue`) видна без обращения к модели, но находится только на втором шаге, когда первый уже записан. Откатывать его приходится вручную.", "Отказ до первой записи: шаг 1, неизвестный вид `Catalogue`.",
      "Поля шагов и зависимости проверяются заранее, вид объекта — нет.", "Прогонять `fqn` каждого шага через разбор адреса на этапе проверки пакета.", "- неизвестный вид объекта\n- неизвестный вид подчинённого узла\n- объект, который создаёт предыдущий шаг: допустим", ["batch.bad"]),
    F("U03", "list_modules: metadataType не знает планов счетов, последовательностей и других видов с модулями", "bsl (modules and code navigation and code search)",
      new(obj("ChartOfAccounts.Основной"), *code("ChartOfAccounts.Основной", "Процедура А()\nКонецПроцедуры\n", "ObjectModule")), [Call("list_modules", {**P, "metadataType": "chartsOfAccounts"}, r"\A\[isError\]", "отказ", 500), Call("search_in_code", {**P, "query": "Процедура", "metadataType": "chartsOfAccounts", "outputMode": "files"}, None, "соседний инструмент этот вид знает", 300)],
      "Фильтр принимает 15 видов. Модули плана счетов, последовательности, хранилища настроек, журнала, регистров бухгалтерии и расчёта видны только в общем списке. На большой конфигурации он обрезан на 1000 строк. У `search_in_code` тот же параметр уже принимает все виды.", "Тот же список видов, что у `search_in_code`.",
      f"`{SRC}tools/impl/ListModulesTool.java:61`, `METADATA_TYPES`.", "Взять список из общего места с `search_in_code`.", "- chartsOfAccounts, sequences, settingsStorages, accountingRegisters\n- неизвестный вид: отказ с перечнем", ["-"], related="#1533: полный список видов уже сделан для `search_in_code`."),
    F("U04", "get_platform_documentation: для глобальной функции сразу подсказывать category=builtin", "bsl (modules and code navigation and code search)",
      [], [Call("get_platform_documentation", {"typeName": "СтрНайти"}, r"Type not found: СтрНайти\s+Available types", "30 случайных типов", 420), Call("get_platform_documentation", {"typeName": "СтрНайти", "category": "builtin"}, None, "с category всё находится", 160)],
      "`СтрНайти` есть среди глобальных функций, и инструмент легко может это проверить. Но ответ — тридцать случайных имён типов, а совет про `category='builtin'` стоит последней строкой. Это лишние слова в контексте и лишний вызов.", "Сразу документация функции или первая строка: «это глобальная функция, передайте category=builtin».",
      "Проверено вызовами.", "Если тип не найден, искать имя среди глобальных функций, и только потом показывать похожие типы.", "- глобальная функция\n- имя, которого нет нигде: как сейчас", ["-"]),
    F("U05", "get_project_errors: отличать интерактивные исправления в колонке Fix registered", "bsl (modules and code navigation and code search)",
      new(*code("Цены", "// Считает цену.\nФункция Цена(Курс) Экспорт\n\tВозврат Курс;\nКонецФункции\n"), {"sleep": 6}),
      [Call("get_project_errors", {**P, "checkId": "doc-comment-parameter-section"}, r"\| yes \|", "Fix registered: yes", 500), Call("apply_quick_fix", {**P, "checkId": "doc-comment-parameter-section", "fqn": "CommonModule.Цены", "moduleType": "Module", "line": 2}, r"INTERACTIVE", "а применить нельзя", 420)],
      "Из четырёх проверок эталона, где в колонке стоит `yes`, три открывают окно EDT, и `apply_quick_fix` отвергает их всегда. Агент тратит на это по вызову на каждое замечание.", "`interactive` вместо `yes`, если исправление лежит в пакете `*.ui`: этот признак `apply_quick_fix` уже умеет определять.",
      f"`{SRC}tools/impl/ApplyQuickFixTool.java:719`, `interactiveFixBundle`.", "Вызвать ту же проверку при построении таблицы.", "- проверка с интерактивным исправлением\n- проверка с обычным исправлением: `yes`", ["-"], related="Отдельный issue: apply_quick_fix отвечает Applied и для обычного исправления, которое ничего не записало."),
    F("U06", "write_module_source append: отделять новый метод пустой строкой", "bsl (modules and code navigation and code search)",
      new(*code("Цены", PRICES)), [Call("write_module_source", {**P, "fqn": "CommonModule.Цены", "mode": "append", "source": "Процедура Новая()\nКонецПроцедуры", "awaitMarkers": False}, None, "", 200), Call("read_module_source", {**P, "fqn": "CommonModule.Цены"}, r"КонецФункции\nПроцедура Новая", "методы слиплись", 500)],
      "`insertBefore` и `insertAfter` сами оставляют между методами ровно одну пустую строку, а `append` приклеивает метод вплотную. Это самый частый способ добавить метод, и код каждый раз приходится править.", "Одна пустая строка, если добавляется метод.", "Справка описывает отступы только для двух режимов вставки.", "Применить к `append` то же правило, когда `source` начинается с объявления метода или его описания.", "- метод после метода\n- комментарий или код тела модуля: без изменений\n- в конце файла уже есть пустая строка", ["-"], related="#695, закрыт: то же исправлено для `insertBefore` и `insertAfter`."),
]
ALL = ERRORS + IMPROVEMENTS

# Попадает в конец ERRORS.md: ошибка есть в журнале и видна в коде, но надёжного способа её вызвать нет.
OBSERVED = f"""## Замечено, но по заказу не повторяется

**Метки в навигаторе могут перестать обновляться.** В двух прогонах 2.33.0 на EDT 2027.1 в журнале появилось исключение:

```
org.eclipse.swt.SWTException: Invalid thread access
  TagDecorationRefresh.schedule(TagDecorationRefresh.java:35)
  TagLabelDecorator.onTagsChanged(TagLabelDecorator.java:92)
```

По коду причина понятна. `{SRC}tags/ui/TagDecorationRefresh.java`: `schedule()` вызывает `Display.timerExec`, а он работает только в потоке окна. Когда `.settings/metadata-tags.yaml` меняется на диске, вызов приходит из слушателя файлов, то есть из другого потока. Флаг `refreshPending` к этому моменту уже поднят и больше не снимается, поэтому следующие изменения меток навигатор тоже не покажет до перезапуска EDT. На master код тот же.

Решение: обернуть вызов в `Display.asyncExec`.

Готового issue здесь нет: попытки вызвать сбой нарочно через инструменты и правкой файла не удались, а в самом окне EDT последствия я не проверял. Прежде чем писать автору, повторите его у себя: включите метки в навигаторе, раскройте в нём объект с меткой и измените файл меток вне EDT.
"""
