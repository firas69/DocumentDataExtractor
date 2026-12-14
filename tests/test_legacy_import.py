import json

import pytest

from blueprint_authoring.legacy import validate_legacy


def test_untrusted_legacy_subset():
    config = {"blueprint_id": "local_layout", "fields": [{"name": "reference", "possible_labels": ["Ref"]}]}
    assert validate_legacy(json.dumps(config).encode(), []) == config
    for bad in [dict(config, blueprint_id="../local"), dict(config, fields=[dict(config["fields"][0], validation={"regex":"x"})])]:
        with pytest.raises(ValueError):
            validate_legacy(json.dumps(bad).encode(), [])
