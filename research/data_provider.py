"""Provider-neutral contract; no external adapters are enabled."""
from typing import Protocol
from dataclasses import dataclass, field
from hashlib import sha256

@dataclass(frozen=True)
class Evidence:
    id: str
    provider: str
    text: str
    source_url: str = ''
    extraction: str = 'user_text'
    authorization: str = 'user_supplied_not_redistribution_license'
    media: tuple = ()

@dataclass
class ProviderResult:
    status: str
    evidence: list[Evidence] = field(default_factory=list)
    reason: str = ''

class DataProvider(Protocol):
    def search(self, query: str, purpose: str) -> ProviderResult: ...
    def fetch(self, reference: str) -> ProviderResult: ...

class DisabledProvider:
    def search(self, query, purpose):
        return ProviderResult('disabled', reason='authorization_and_cost_not_confirmed')
    def fetch(self, reference):
        return ProviderResult('disabled', reason='no_automatic_link_access')

class UserMaterialProvider:
    def ingest(self, text: str, source_url: str = '') -> Evidence:
        if not text.strip() or len(text) > 10000:
            raise ValueError('material_text_length')
        return Evidence(sha256(text.encode()).hexdigest()[:16], 'user_material', text, source_url)
    def search(self, query, purpose):
        return ProviderResult('unsupported', reason='user_material_is_not_web_search')
    def fetch(self, reference):
        return ProviderResult('needs_user_text', reason='links_are_provenance_only')
