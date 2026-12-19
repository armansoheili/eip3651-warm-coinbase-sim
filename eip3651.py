"""EIP-3651 warm COINBASE simulator.

EIP-2929 (Berlin) made the first access to an account in a transaction
"cold" (2,600 gas) and later accesses "warm" (100 gas).  Contracts that
pay the block builder -- MEV searchers tipping the coinbase, for example
-- therefore paid the cold price on every single transaction, even though
the coinbase is touched by the protocol itself when the block reward and
priority fees are settled.

EIP-3651 (Shanghai) fixes that one case: the coinbase address is added
to the transaction's accessed-addresses set before execution starts, so
the first access to it is already warm.

This module models that accessed set and the gas accounting around it.
It is a teaching model, not a client: storage slots, precompiles and the
sender/recipient warming rules of EIP-2929 are out of scope.

>>> coinbase = "0x00000000000000000000000000000000000000cb"
>>> tx = TransactionAccess(coinbase)            # Shanghai rules
>>> tx.is_warm(coinbase)
True
>>> tx.access(coinbase)                          # first touch: warm
100
>>> legacy = TransactionAccess(coinbase, warm_coinbase=False)
>>> legacy.access(coinbase)                      # pre-Shanghai: cold
2600
>>> legacy.access(coinbase)                      # ...then warm
100
>>> compare([coinbase, coinbase], coinbase)["saving"]
2500
"""

from dataclasses import dataclass, field

# EIP-2929 account-access prices.
COLD_ACCOUNT_ACCESS_COST = 2600
WARM_ACCOUNT_ACCESS_COST = 100

# Opcodes whose address operand goes through the accessed-addresses set
# under EIP-2929, and which therefore get cheaper when the operand is
# the (now warm) coinbase.
ACCOUNT_ACCESS_OPCODES = (
    "BALANCE",
    "EXTCODESIZE",
    "EXTCODECOPY",
    "EXTCODEHASH",
    "CALL",
    "CALLCODE",
    "DELEGATECALL",
    "STATICCALL",
    "SELFDESTRUCT",
)


def normalize_address(address):
    """Return ``address`` as a lowercase ``0x`` + 40-hex-char string.

    Accepts an int or a hex string with or without the ``0x`` prefix.

    >>> normalize_address(0xCB)
    '0x00000000000000000000000000000000000000cb'
    >>> normalize_address("0xABCDEF0000000000000000000000000000001234")
    '0xabcdef0000000000000000000000000000001234'
    >>> normalize_address("0x123")
    Traceback (most recent call last):
    ...
    ValueError: address must be 20 bytes
    """
    if isinstance(address, int):
        if not 0 <= address < 2**160:
            raise ValueError("address out of range")
        return "0x%040x" % address
    text = str(address).strip().lower()
    if text.startswith("0x"):
        text = text[2:]
    if len(text) != 40:
        raise ValueError("address must be 20 bytes")
    int(text, 16)  # raises ValueError on non-hex input
    return "0x" + text


def is_account_access_opcode(name):
    """True if ``name`` pays the cold/warm account-access price.

    >>> is_account_access_opcode("CALL")
    True
    >>> is_account_access_opcode("sload")   # storage slots are separate
    False
    """
    return str(name).upper() in ACCOUNT_ACCESS_OPCODES


@dataclass
class TransactionAccess:
    """The accessed-addresses set of one transaction.

    With ``warm_coinbase=True`` (Shanghai / EIP-3651) the coinbase starts
    in the set; with ``False`` the set starts empty, as before Shanghai.
    The set is per-transaction: a new transaction starts cold again for
    every address except the coinbase.

    >>> cb = "0x" + "11" * 20
    >>> other = "0x" + "22" * 20
    >>> tx = TransactionAccess(cb)
    >>> tx.access(other), tx.access(other), tx.access(cb)
    (2600, 100, 100)
    >>> tx.total_gas, tx.cold_accesses, tx.warm_accesses
    (2800, 1, 2)
    >>> tx.coinbase_saving()      # one coinbase touch: 2600 -> 100
    2500
    >>> TransactionAccess(cb).coinbase_saving()   # never touched: no saving
    0
    """

    coinbase: str
    warm_coinbase: bool = True
    _accessed: set = field(default_factory=set, repr=False)
    total_gas: int = 0
    cold_accesses: int = 0
    warm_accesses: int = 0
    _coinbase_touches: int = field(default=0, repr=False)

    def __post_init__(self):
        self.coinbase = normalize_address(self.coinbase)
        if self.warm_coinbase:
            self._accessed.add(self.coinbase)

    def is_warm(self, address):
        """True if accessing ``address`` now would cost the warm price.

        >>> tx = TransactionAccess("0x" + "11" * 20)
        >>> tx.is_warm("0x" + "11" * 20), tx.is_warm("0x" + "22" * 20)
        (True, False)
        """
        return normalize_address(address) in self._accessed

    def access(self, address):
        """Access ``address``; return the gas charged for this access."""
        address = normalize_address(address)
        if address == self.coinbase:
            self._coinbase_touches += 1
        if address in self._accessed:
            cost = WARM_ACCOUNT_ACCESS_COST
            self.warm_accesses += 1
        else:
            cost = COLD_ACCOUNT_ACCESS_COST
            self.cold_accesses += 1
            self._accessed.add(address)
        self.total_gas += cost
        return cost

    def access_many(self, addresses):
        """Access each address in order; return the list of charges.

        >>> cb = "0x" + "11" * 20
        >>> TransactionAccess(cb).access_many([cb, cb, "0x" + "22" * 20])
        [100, 100, 2600]
        """
        return [self.access(address) for address in addresses]

    def coinbase_saving(self):
        """Gas saved by EIP-3651 in this transaction so far.

        The saving is exactly one cold-to-warm difference (2,500) if the
        coinbase is touched at least once, and zero otherwise: warming
        is free, and touches after the first were warm either way.
        """
        if not self.warm_coinbase or self._coinbase_touches == 0:
            return 0
        return COLD_ACCOUNT_ACCESS_COST - WARM_ACCOUNT_ACCESS_COST


def simulate(addresses, coinbase, warm_coinbase=True):
    """Run ``addresses`` through one transaction and summarise the cost.

    >>> cb = "0x" + "11" * 20
    >>> simulate([cb, "0x" + "22" * 20, cb], cb)
    {'total_gas': 2800, 'cold_accesses': 1, 'warm_accesses': 2, 'coinbase_saving': 2500}
    >>> simulate([cb], cb, warm_coinbase=False)["total_gas"]
    2600
    """
    tx = TransactionAccess(coinbase, warm_coinbase=warm_coinbase)
    tx.access_many(addresses)
    return {
        "total_gas": tx.total_gas,
        "cold_accesses": tx.cold_accesses,
        "warm_accesses": tx.warm_accesses,
        "coinbase_saving": tx.coinbase_saving(),
    }


def compare(addresses, coinbase):
    """Compare the same access pattern before and after EIP-3651.

    >>> cb = "0x" + "11" * 20
    >>> result = compare([cb, cb, cb], cb)
    >>> result["legacy_gas"], result["shanghai_gas"], result["saving"]
    (2800, 300, 2500)
    >>> compare(["0x" + "22" * 20], cb)["saving"]   # coinbase untouched
    0
    """
    legacy = simulate(addresses, coinbase, warm_coinbase=False)
    shanghai = simulate(addresses, coinbase, warm_coinbase=True)
    return {
        "legacy_gas": legacy["total_gas"],
        "shanghai_gas": shanghai["total_gas"],
        "saving": legacy["total_gas"] - shanghai["total_gas"],
    }


def first_coinbase_access_cost(warm_coinbase=True):
    """Cost of the first account-access opcode aimed at the coinbase.

    >>> first_coinbase_access_cost(), first_coinbase_access_cost(False)
    (100, 2600)
    """
    return WARM_ACCOUNT_ACCESS_COST if warm_coinbase else COLD_ACCOUNT_ACCESS_COST


def saving_percent():
    """Percentage cut on that first coinbase access, rounded to 2 dp.

    >>> saving_percent()
    96.15
    """
    saving = COLD_ACCOUNT_ACCESS_COST - WARM_ACCOUNT_ACCESS_COST
    return round(100 * saving / COLD_ACCOUNT_ACCESS_COST, 2)


def max_block_saving(transactions_touching_coinbase):
    """Upper-bound EIP-3651 saving for a block.

    Each transaction that touches the coinbase saves at most 2,500 gas,
    because the accessed set resets between transactions.

    >>> max_block_saving(0), max_block_saving(1), max_block_saving(200)
    (0, 2500, 500000)
    """
    if transactions_touching_coinbase < 0:
        raise ValueError("transaction count cannot be negative")
    per_tx = COLD_ACCOUNT_ACCESS_COST - WARM_ACCOUNT_ACCESS_COST
    return per_tx * transactions_touching_coinbase


if __name__ == "__main__":
    import doctest

    failures, tests = doctest.testmod()
    print(f"{tests} doctests, {failures} failures")
    raise SystemExit(1 if failures else 0)
