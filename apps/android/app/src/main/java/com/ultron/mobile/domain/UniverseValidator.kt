package com.ultron.mobile.domain

import kotlinx.serialization.Serializable

@Serializable
enum class AssetClass {
    FOREX,
    GOLD,
}

class UniverseValidationException(message: String) : IllegalArgumentException(message)

data class ValidatedPair(
    val baseCurrency: String,
    val quoteCurrency: String,
    val assetClass: AssetClass,
    val canonicalSymbol: String,
)

object UniverseValidator {
    val ALLOWED_FIAT_CURRENCIES: Set<String> = setOf(
        "USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD",
        "SEK", "NOK", "DKK", "SGD", "HKD", "CNH", "CNY", "ZAR",
        "MXN", "TRY", "PLN", "CZK", "HUF", "INR", "BRL", "THB", "ILS",
    )

    val FORBIDDEN_METAL_PREFIXES: Set<String> = setOf("XAG", "XPT", "XPD")

    val FORBIDDEN_ASSET_TOKENS: Set<String> = setOf(
        "BTC", "ETH", "LTC", "XRP", "SOL", "ADA", "DOGE", "BNB", "AVAX", "USDT", "USDC",
        "XAG", "XPT", "XPD",
        "WTI", "BRENT", "USOIL", "UKOIL", "NGAS",
        "SPX", "NDX", "US30", "US500", "NAS100", "GER40", "UK100", "NIFTY", "BANKNIFTY",
        "BOND", "ZB", "ZN",
        "AAPL", "MSFT", "NVDA", "AMD", "INTC", "TSLA",
    )

    private val INDEX_DIGIT_TOKENS: Set<String> = setOf(
        "US30", "US500", "NAS100", "GER40", "UK100", "SPX", "NIFTY",
    )

    private val PAIR_REGEX = Regex("^([A-Z]{3})[/_-]?([A-Z]{3})$")
    private val OPTION_FUTURE_REGEX = Regex("(?:\\d{6}[CP]\\d+|CALL|PUT|FUT)")

    fun parseAndValidatePair(
        symbol: String,
        allowedFiat: Set<String> = ALLOWED_FIAT_CURRENCIES,
    ): ValidatedPair {
        val raw = symbol.trim().uppercase()
        if (raw.isEmpty()) {
            throw UniverseValidationException("Instrument symbol cannot be empty")
        }

        if (raw.any { it.isDigit() } && INDEX_DIGIT_TOKENS.any { it in raw }) {
            throw UniverseValidationException(
                "Instrument '$symbol' rejected: indices/CFDs are outside ULTRON Forex+Gold scope"
            )
        }
        if (OPTION_FUTURE_REGEX.containsMatchIn(raw)) {
            throw UniverseValidationException(
                "Instrument '$symbol' rejected: options/futures are outside ULTRON Forex+Gold scope"
            )
        }

        val cleaned = raw.replace(Regex("[/_-]"), "")
        if (raw in FORBIDDEN_ASSET_TOKENS || cleaned in FORBIDDEN_ASSET_TOKENS) {
            throw UniverseValidationException(
                "Instrument '$symbol' rejected: outside ULTRON Forex+Gold scope"
            )
        }

        val match = PAIR_REGEX.matchEntire(raw)
        if (match == null) {
            for (forbidden in FORBIDDEN_ASSET_TOKENS) {
                if (forbidden in cleaned) {
                    throw UniverseValidationException(
                        "Instrument '$symbol' rejected: '$forbidden' is outside ULTRON Forex+Gold scope"
                    )
                }
            }
            throw UniverseValidationException(
                "Instrument '$symbol' rejected: must be a 6-letter Gold/Forex pair (e.g. XAUUSD, EURUSD)"
            )
        }

        val base = match.groupValues[1]
        val quote = match.groupValues[2]

        if (base in FORBIDDEN_METAL_PREFIXES || quote in FORBIDDEN_METAL_PREFIXES) {
            val metal = if (base in FORBIDDEN_METAL_PREFIXES) base else quote
            throw UniverseValidationException(
                "Instrument '$symbol' rejected: non-Gold precious metal '$metal' is excluded"
            )
        }
        if (base in FORBIDDEN_ASSET_TOKENS || quote in FORBIDDEN_ASSET_TOKENS) {
            val bad = if (base in FORBIDDEN_ASSET_TOKENS) base else quote
            throw UniverseValidationException(
                "Instrument '$symbol' rejected: '$bad' is outside ULTRON Forex+Gold scope"
            )
        }
        if (base == quote) {
            throw UniverseValidationException(
                "Instrument '$symbol' rejected: base and quote currencies cannot be identical"
            )
        }
        if (quote == "XAU") {
            throw UniverseValidationException(
                "Instrument '$symbol' rejected: XAU must be the base currency (e.g. XAUUSD)"
            )
        }
        if (base == "XAU") {
            if (quote !in allowedFiat) {
                throw UniverseValidationException(
                    "Instrument '$symbol' rejected: unsupported Gold quote currency '$quote'"
                )
            }
            return ValidatedPair(
                baseCurrency = base,
                quoteCurrency = quote,
                assetClass = AssetClass.GOLD,
                canonicalSymbol = "$base$quote",
            )
        }
        if (base in allowedFiat && quote in allowedFiat) {
            return ValidatedPair(
                baseCurrency = base,
                quoteCurrency = quote,
                assetClass = AssetClass.FOREX,
                canonicalSymbol = "$base$quote",
            )
        }

        throw UniverseValidationException(
            "Instrument '$symbol' rejected: unrecognized currency leg ($base/$quote)"
        )
    }
}
