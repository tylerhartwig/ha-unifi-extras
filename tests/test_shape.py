from custom_components.unifi_extras.shape import compare, shape

NEEDS = ("data[].mac",)
KNOWN = shape({"data": [{"mac": "x", "rate": 1}]})


def test_shape_holds_no_values_or_identifying_keys():
    result = shape({"02:00:00:00:00:01": {"10.0.0.9": ["secret", 1.5, None]}})
    assert result == {
        ".": ["object"],
        "{mac}": ["object"],
        "{mac}.{ip}": ["array"],
        "{mac}.{ip}[]": ["null", "number", "string"],
    }


def test_same_shape_is_ok():
    drift = compare(KNOWN, KNOWN, NEEDS)
    assert (drift.status, drift.notes) == ("OK", [])


def test_losing_a_needed_field_breaks():
    assert compare(KNOWN, shape({"data": [{"rate": 1}]}), NEEDS).status == "BROKEN"


def test_needed_field_changing_type_breaks():
    assert compare(KNOWN, shape({"data": [{"mac": 5, "rate": 1}]}), NEEDS).status == "BROKEN"


def test_empty_list_is_inconclusive_not_ok():
    assert compare(KNOWN, shape({"data": []}), NEEDS).status == "INCONCLUSIVE"


def test_missing_list_breaks():
    assert compare(KNOWN, shape({"error": "x"}), NEEDS).status == "BROKEN"


def test_other_changes_are_only_notes():
    drift = compare(KNOWN, shape({"data": [{"mac": "x", "extra": True}]}), NEEDS)
    assert drift.status == "OK"
    assert drift.notes == ["data[].rate: not seen", "data[].extra: new"]


def test_top_level_list():
    known = shape([{"mac": "x"}])
    assert compare(known, shape([]), ("[].mac",)).status == "INCONCLUSIVE"
