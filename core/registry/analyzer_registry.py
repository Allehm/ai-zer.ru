import importlib
import pkgutil
from pathlib import Path
from typing import Dict, List, Type

from analyzers.base_analyzer import BaseAnalyzer


class AnalyzerRegistry:
    def __init__(self):
        self._analyzers: Dict[str, List[Type[BaseAnalyzer]]] = {
            "seo": [],
            "technical": [],
            "commercial": [],
            "ai": [],
        }

    async def discover_analyzers(self):
        """Импортирует все модули из analyzers/seo, technical, commercial, ai."""
        categories = ["seo", "technical", "commercial", "ai"]
        for cat in categories:
            try:
                package = importlib.import_module(f"analyzers.{cat}")
            except ImportError:
                continue
            package_path = Path(package.__file__).parent if package.__file__ else None
            if not package_path:
                continue
            for module_info in pkgutil.iter_modules([str(package_path)]):
                module = importlib.import_module(f"analyzers.{cat}.{module_info.name}")
                for attr_name in dir(module):
                    attr = getattr(module, attr_name)
                    if isinstance(attr, type) and issubclass(attr, BaseAnalyzer) and attr is not BaseAnalyzer:
                        self._analyzers[cat].append(attr)

    def register(self, category: str, analyzer_class: Type[BaseAnalyzer]):
        if category in self._analyzers:
            self._analyzers[category].append(analyzer_class)

    def get_analyzers(self, category: str = None) -> List[Type[BaseAnalyzer]]:
        if category:
            return self._analyzers.get(category, [])
        result = []
        for lst in self._analyzers.values():
            result.extend(lst)
        return result