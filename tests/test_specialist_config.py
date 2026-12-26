import os
import json
import unittest
from unittest.mock import patch

from specialists import PROVIDER_URLS, SPECIALISTS, SpecialistTeam, key_setting


class SpecialistConfigTest(unittest.TestCase):
    def test_default_models_are_preserved(self):
        keys = {key_setting(agent): "test-key" for agent in SPECIALISTS}
        with patch.dict(os.environ, keys, clear=True):
            team = SpecialistTeam()
        self.assertEqual({agent: model.model for agent, model in team.models.items()},
                         {agent: spec.model for agent, spec in SPECIALISTS.items()})

    def test_optional_model_override(self):
        keys = {key_setting(agent): "test-key" for agent in SPECIALISTS}
        keys["UPI_SPECIALIST_MODEL"] = "example/model"
        with patch.dict(os.environ, keys, clear=True):
            team = SpecialistTeam()
        self.assertEqual({model.model for model in team.models.values()}, {"example/model"})

    def test_provider_assignment_uses_its_own_key(self):
        settings = {key_setting("verification-coach"): "gemini-test-key",
                    "UPI_REVIEW_MODELS": json.dumps({"verification-coach": {
                        "provider": "gemini", "model": "gemini-test"}})}
        with patch.dict(os.environ, settings, clear=True):
            model = SpecialistTeam().models["verification-coach"]
        self.assertEqual((model.base_url, model.model, model.api_key),
                         (PROVIDER_URLS["gemini"], "gemini-test", "gemini-test-key"))

    def test_unknown_provider_is_rejected(self):
        settings = {"UPI_REVIEW_MODELS": json.dumps({"verification-coach": {
            "provider": "https://example.com", "model": "test"}})}
        with patch.dict(os.environ, settings, clear=True), self.assertRaises(ValueError):
            SpecialistTeam()


if __name__ == "__main__":
    unittest.main()
