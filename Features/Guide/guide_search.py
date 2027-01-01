"""
Guide search

Indexes a guide's page tree and ranks pages for a member's question. No Discord
and no database here, so it can be tested on a guide file alone.

How a page is scored (rewritten 2026-12-19 after "how do i start uno" opened
Start Here):

- A question is reduced to its meaningful words: filler ("how", "do", "the")
  is dropped, punctuation is ignored and simple endings are folded
  ("games" = "game", "counting" = "count").
- A word counts for more the fewer pages use it: "hangman" outweighs "game",
  which outweighs "server".
- Where the word sits matters: page name, then description, then a heading,
  then the body. Repeats add less each time.
- The score is the share of the question the page answers (0 to 100), so a
  page that covers both words of "start uno" beats one that only has "start"
  in its name, and a question about something the guide never mentions scores
  low everywhere.
- A misspelt word is matched to the closest word the guide uses, for less.
- A page is known by its name and by each part of it: "Games: Uno, Hangman,
  Tic-Tac-Toe" answers to "games", "uno", "hangman" and "tic tac toe". Asking
  for exactly one of those opens the page; naming one inside a longer
  question adds to its score.
- The verb of a question ("play", "start", "join") and a plain "help" say
  little about which page is meant, so they count for less than the thing
  asked about.
"""

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from rapidfuzz import fuzz, process

from storage.log import get_logger

logger = get_logger("Guide")

# A question's exact page name scores this, above anything a partial match can reach.
EXACT_LABEL_SCORE = 200
# A question that is exactly one part of a page's name ("uno" for "Games: Uno, ...").
EXACT_ALIAS_SCORE = 150
# The most any other match can score.
_PARTIAL_CEILING = 99
# Added when a longer question names the page, in proportion to how much of the
# question that name is.
_NAMED_BONUS = 40
# Below this a page is not listed at all.
MIN_RESULT_SCORE = 10

# Where a word sits on the page.
_LABEL_WEIGHT = 5.0
_DESCRIPTION_WEIGHT = 3.0
_HEADING_WEIGHT = 2.0
_BODY_WEIGHT = 1.0
# How fast repeats stop adding: weight / (weight + this).
_SATURATION = 1.5

# A misspelt word: how close it has to be, how short it may be, what it is worth.
_FUZZY_CUTOFF = 80
_FUZZY_MIN_LENGTH = 4
_FUZZY_WORTH = 0.8
# A word the guide never uses still counts against a page, at this share of a rare word.
_UNKNOWN_SHARE = 0.7

# What the verb of a question, or a plain "help", is worth beside the thing asked about.
_WEAK_WORD_WORTH = 0.3

_MAX_QUERY_LENGTH = 200
_MAX_QUERY_TERMS = 12

# Mentions, channel links, custom emoji and web addresses carry ids, not words.
_NOISE = re.compile(r"<a?:\w+:\d+>|<[@#][!&]?\d+>|https?://\S+")
_APOSTROPHES = re.compile(r"['\u2019`]")
_WORD = re.compile(r"[^\W_]+(?:-[^\W_]+)*")
_VOWELS = set("aeiouy")
# What separates the parts of a page name.
_LABEL_PARTS = re.compile(r"[:(),/&|]|\s-\s|\band\b|\bor\b", re.IGNORECASE)

STOP_WORDS = frozenset("""
a an the and or but if so to of in on at by for from with into about as out
is are am was were be been being do does did done can could should would will
shall may might must have has had i im me my mine we us our you your yours he
she it its they them their this that these those there here what whats which
who whom whose when where wheres why how hows not no yes any some all each
every just only also too very much many more most please thanks thank hi hello
hey someone anyone something anything tell show know want need like get got go
going
""".split())


# Verbs a question is asked with. They say what the member wants to do, not what
# about, so they are worth less than the other words (compared folded, see stem).
ACTION_VERBS = frozenset("""
play start begin join use using find make open see check work take give look
try view read access enter participate part do
""".split())

# Asking for help says the same little: "help me with counting" is about counting,
# not about the Get Help page. Alone, "help" is still that page's name.
GENERIC_HELP = frozenset("help info information guide tip advice explain".split())

# The words of a question that count for less than the thing asked about.
WEAK_WORDS = ACTION_VERBS | GENERIC_HELP


def stem(word: str) -> str:
	"""Fold the common English endings so "games" and "game" are one word."""
	if len(word) > 4 and word.endswith("ies"):
		word = word[:-3] + "y"
	elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
		word = word[:-1]
	for ending, longer_than in (("ing", 5), ("ed", 4)):
		if len(word) > longer_than and word.endswith(ending) and not word.endswith("eed"):
			base = word[:-len(ending)]
			# "running" -> "run", but "adding" keeps "add".
			if len(base) > 3 and base[-1] == base[-2] and base[-1] not in "lsz":
				base = base[:-1]
			if len(base) >= 3 and _VOWELS & set(base):
				word = base
			break
	return word


def tokenize(text: str, joined: bool = True) -> List[str]:
	"""The meaningful words of a text, folded, in order, repeats kept.

	A hyphenated word gives its parts and the joined form, so "tic-tac-toe",
	"tic tac toe" and "tictactoe" all meet. ``joined=False`` leaves the joined
	form out, for comparing a question with a page name word for word.
	"""
	text = _NOISE.sub(" ", (text or "").lower())
	text = _APOSTROPHES.sub("", text)
	words: List[str] = []
	for match in _WORD.finditer(text):
		parts = match.group(0).split("-")
		if joined and len(parts) > 1:
			parts.append("".join(parts))
		for part in parts:
			if len(part) < 2 or part in STOP_WORDS:
				continue
			if part.isdigit() and len(part) > 6:
				continue
			words.append(stem(part))
	return words


def query_terms(query: str) -> List[str]:
	"""A question's meaningful words, each once, in the order asked."""
	terms: List[str] = []
	for term in tokenize((query or "")[:_MAX_QUERY_LENGTH]):
		if term not in terms:
			terms.append(term)
	return terms[:_MAX_QUERY_TERMS]


def label_aliases(label: str) -> List[frozenset]:
	"""The names a page answers to: each part of its label, as a set of words."""
	aliases: List[frozenset] = []
	for part in _LABEL_PARTS.split(label or ""):
		words = frozenset(tokenize(part, joined=False))
		if words and words not in aliases:
			aliases.append(words)
	return aliases


class SearchEngine:
	"""Indexes guide page trees and ranks pages for a question."""

	def __init__(self):
		self.content_index: Dict[int, Dict[str, dict]] = {}  # guild_id -> {page_id: indexed_data}
		self._stats: Dict[int, dict] = {}  # guild_id -> word statistics over that guide

	def index_guide(self, guide_data: Dict[str, Any], guild_id: int):
		"""Index all pages in a guide for searching."""
		guild_index: Dict[str, dict] = {}

		pages = guide_data.get("pages", [])
		self._index_pages(pages, guild_index, path=[])

		page_count = len(guild_index)
		page_frequency: Dict[str, int] = {}
		for data in guild_index.values():
			for term in data["terms"]:
				page_frequency[term] = page_frequency.get(term, 0) + 1

		self.content_index[guild_id] = guild_index
		self._stats[guild_id] = {
			"rarity": {
				term: self._rarity(count, page_count) for term, count in page_frequency.items()
			},
			"unknown": self._rarity(1, page_count) * _UNKNOWN_SHARE,
			"vocabulary": sorted(t for t in page_frequency if len(t) >= _FUZZY_MIN_LENGTH),
		}
		logger.info(f"Indexed {len(guild_index)} pages for guild {guild_id}")

	def forget(self, guild_id: int) -> None:
		"""Drop a server's index, so a search finds nothing of a guide it no longer has."""
		self.content_index.pop(guild_id, None)
		self._stats.pop(guild_id, None)

	@staticmethod
	def _rarity(pages_with_word: int, page_count: int) -> float:
		"""What a word is worth: more the fewer pages use it."""
		return math.log(1 + (page_count - pages_with_word + 0.5) / (pages_with_word + 0.5))

	def _index_pages(self, pages: list, index: dict, path: list):
		"""Recursively index pages."""
		for page in pages:
			if not isinstance(page, dict):
				continue

			page_id = page.get("id", "")
			label = page.get("label", "") or ""
			description = page.get("description", "") or ""

			# Extract text from content components
			content_text = ""
			content = page.get("content")
			if content and "components" in content:
				content_text = self._extract_text_from_components(content["components"])

			heading_lines = []
			body_lines = []
			for line in content_text.splitlines():
				(heading_lines if line.lstrip().startswith("#") else body_lines).append(line)

			terms: Dict[str, float] = {}
			for text, weight in (
				(label, _LABEL_WEIGHT),
				(description, _DESCRIPTION_WEIGHT),
				("\n".join(heading_lines), _HEADING_WEIGHT),
				("\n".join(body_lines), _BODY_WEIGHT),
			):
				for term in tokenize(text):
					terms[term] = terms.get(term, 0.0) + weight

			index[page_id] = {
				"label": label,
				"description": description,
				"terms": terms,
				"label_terms": frozenset(tokenize(label, joined=False)),
				"aliases": label_aliases(label),
				"path": list(path),
				"page": page,
			}

			# Index children
			children = page.get("children", [])
			if children:
				self._index_pages(children, index, path + [label])

	def _extract_text_from_components(self, components: list) -> str:
		"""Walk V2 component trees and extract all text content."""
		texts = []
		for comp in components:
			if not isinstance(comp, dict):
				continue
			comp_type = comp.get("type")
			if comp_type == "text":
				texts.append(comp.get("content", ""))
			elif comp_type == "section":
				for sub in comp.get("content", []):
					if isinstance(sub, dict) and sub.get("type") == "text":
						texts.append(sub.get("content", ""))
			elif comp_type == "container":
				texts.append(self._extract_text_from_components(comp.get("components", [])))
		return "\n".join(t for t in texts if isinstance(t, str))

	def _resolve_terms(self, terms: List[str], stats: dict) -> List[Tuple[Optional[str], float, float]]:
		"""Each question word as (the guide's word or None, its worth, its rarity)."""
		rarity = stats["rarity"]
		resolved = []
		for term in terms:
			verb = _WEAK_WORD_WORTH if term in WEAK_WORDS else 1.0
			if term in rarity:
				resolved.append((term, 1.0, rarity[term] * verb))
				continue
			close = None
			if len(term) >= _FUZZY_MIN_LENGTH and stats["vocabulary"]:
				close = process.extractOne(
					term, stats["vocabulary"], scorer=fuzz.ratio, score_cutoff=_FUZZY_CUTOFF
				)
			if close:
				resolved.append((close[0], _FUZZY_WORTH, rarity[close[0]] * verb))
			else:
				resolved.append((None, 0.0, stats["unknown"] * verb))
		return resolved

	def smart_search(self, query: str, guild_id: int, limit: int = 5) -> List[Tuple[str, int, str]]:
		"""Search indexed content. Returns [(page_id, score, label), ...], best first.

		The score is 0 to 99 (the share of the question the page answers, plus
		a bonus when the question names the page), EXACT_ALIAS_SCORE when the
		question is one part of the page's name, or EXACT_LABEL_SCORE when it
		is the whole name.
		"""
		guild_index = self.content_index.get(guild_id, {})
		stats = self._stats.get(guild_id)
		if not guild_index or not stats:
			return []

		terms = query_terms(query)
		if not terms:
			return []
		asked = frozenset(tokenize((query or "")[:_MAX_QUERY_LENGTH], joined=False))
		resolved = self._resolve_terms(terms, stats)
		total = sum(rarity for _, _, rarity in resolved)
		if total <= 0:
			return []

		results = []
		for position, (page_id, data) in enumerate(guild_index.items()):
			if asked == data["label_terms"]:
				score = EXACT_LABEL_SCORE
			elif asked in data["aliases"]:
				score = EXACT_ALIAS_SCORE
			else:
				page_terms = data["terms"]
				earned = 0.0
				for term, worth, rarity in resolved:
					weight = page_terms.get(term, 0.0) if term else 0.0
					if weight:
						earned += rarity * worth * weight / (weight + _SATURATION)
				# The question names this page: the words of every part of the
				# page's name that the question holds in full.
				named = set()
				for alias in (data["label_terms"], *data["aliases"]):
					if alias and alias <= asked:
						named |= alias
				named_share = sum(
					rarity for term, worth, rarity in resolved if worth == 1.0 and term in named
				) / total
				score = min(
					_PARTIAL_CEILING,
					round(100 * earned / total + _NAMED_BONUS * named_share),
				)

			if score >= MIN_RESULT_SCORE:
				results.append((page_id, score, data["label"], len(data["path"]), position))

		# Best score first; on a tie the page nearer the top of the guide.
		results.sort(key=lambda r: (-r[1], r[3], r[4]))
		return [(page_id, score, label) for page_id, score, label, _, _ in results[:limit]]
