"""News provider registrations."""
from app.services.providers.registry import registry

from app.services.providers.categories.news.cryptocompare_news import CryptoCompareNewsProvider
from app.services.providers.categories.news.cryptopanic import CryptoPanicProvider
from app.services.providers.categories.news.cls_cn import CLSNewsProvider
from app.services.providers.categories.news.crypto_rss import CryptoRSSProvider
from app.services.providers.categories.news.finnhub import FinnhubProvider
from app.services.providers.categories.news.tiingo import TiingoProvider
from app.services.providers.categories.news.web_search import (
    BochaSearchProvider,
    BraveSearchProvider,
    TavilySearchProvider,
)


for _cls in (
    CryptoCompareNewsProvider,
    CryptoPanicProvider,
    CLSNewsProvider,
    CryptoRSSProvider,
    FinnhubProvider,
    TiingoProvider,
    TavilySearchProvider,
    BochaSearchProvider,
    BraveSearchProvider,
):
    registry.register(_cls)
