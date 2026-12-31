from findit.models.ports import ModelInfo, Role


class FixtureEmbedder:
    """Deterministic coordinates for tests. No language quality inference."""

    table = {"A": (1., 0., 0.), "B": (.6, .8, 0.), "C": (0., 1., 0.), "q": (1., 0., 0.)}

    def describe(self):
        return ModelInfo("three-axis-fixture", "1"*64, "2"*64, 3, "1", fixture=True)

    def encode(self, role: Role, texts):
        return [self.table[text] for text in texts]
