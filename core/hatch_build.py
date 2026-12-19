"""Bundle the shared /spec folder into the package as jester_core/_spec.

Building from the repo, ../spec exists and is copied in. Building a wheel from the sdist, the sdist already
holds jester_core/_spec, so nothing needs adding.
"""

from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class SpecHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version, build_data):
        spec = Path(self.root).parent / "spec"
        if (spec / "actions.json").is_file():
            build_data["force_include"][str(spec)] = "jester_core/_spec"
