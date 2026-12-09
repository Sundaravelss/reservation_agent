from meetings_agent.property_directory import DIRECTORY, find_property


def test_official_directory_is_separate_from_inventory():
    assert len(DIRECTORY["properties"]) == 5968
    property = find_property("Can you check hotel code 0336?")
    assert property["url"] == "https://all.accor.com/hotel/0336/index.en.shtml"
    assert property["availability"] == "unknown"
    assert find_property("hotel code NOTREAL") is None
    assert find_property("dec 25 2026") is None
