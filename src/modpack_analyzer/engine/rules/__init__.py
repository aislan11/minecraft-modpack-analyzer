"""Built-in diagnostic rules. Importing this package registers them all."""

from modpack_analyzer.engine.rules import (  # noqa: F401
    classloading,
    crash,
    datapack,
    dependencies,
    duplicates,
    graphics,
    java,
    loading,
    memory,
    mixin,
    registry,
    resources,
)
