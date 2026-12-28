import json

from scripts import ui_code


def test_chunk_map_uses_names_where_given():
    entry = 'r.u=e=>(({1:"flows"}[e]||e)+"."+{1:"aa11",22:"bb22"}[e]+".js"),x'
    assert ui_code.chunk_files(entry) == ["flows.aa11.js", "22.bb22.js"]


def test_app_ids_combine_category_and_application():
    code = r'{393253:{name:"Microsoft Teams",category_id:6},41:{name:"A \"B\"",category_id:0}}'
    assert ui_code.parse_apps(code) == {(6 << 16) + 37: "Microsoft Teams", 41: 'A "B"'}


def test_shipped_app_table_has_the_common_meeting_apps():
    table = json.loads(ui_code.APPS.read_text())
    assert {"Zoom", "Microsoft Teams", "Google Meet", "Webex"} <= set(table.values())
