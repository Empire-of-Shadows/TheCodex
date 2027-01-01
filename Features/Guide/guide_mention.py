"""
Guide Mention Listener

When the bot is mentioned in a message, searches the guide for relevant content
and renders the result using Components V2 via GuideRenderer.

Replaces the old KEYWORD_MAP-based approach with search-based matching.
"""

import os
import time

from discord.ext import commands

from Features.Guide.guide import guide_manager, post_guide
from Features.Guide.guide_store import GuideNotPublished
from Features.Guide.guide_search import query_terms, tokenize
from storage.settings.config_manager import get_config
from storage.log import get_logger
from utils.assets import ART_GUIDE_HOME

logger = get_logger("GuideMentionListener")

# Per-user throttle so a single user can't spam mention-triggered searches.
_COOLDOWN_SECONDS = 2.0
_last_used: dict[tuple[int, int], float] = {}


def _on_cooldown(guild_id: int, user_id: int) -> bool:
	now = time.monotonic()
	key = (guild_id, user_id)
	if now - _last_used.get(key, 0.0) < _COOLDOWN_SECONDS:
		return True
	_last_used[key] = now
	# Opportunistic prune so the map can't grow without bound.
	if len(_last_used) > 10000:
		cutoff = now - 60
		for k, t in list(_last_used.items()):
			if t < cutoff:
				_last_used.pop(k, None)
	return False

# Generic help trigger words
HELP_WORDS = {
	"help", "assistance", "guidance", "support", "info", "information",
	"instructions", "how to", "manual", "faq", "troubleshoot",
	"troubleshooting", "guide", "explanation", "overview", "help menu",
	"usage", "tips", "learn", "details", "advice", "solution", "issues",
}

# The same words as the search reads them (folded, filler dropped).
_HELP_TERMS = frozenset(term for word in HELP_WORDS for term in tokenize(word))

# Minimum search score to open a page (lower = more permissive). The score is the
# share of the question a page answers, 0 to 100 (see guide_search.py): 30 means a
# page has to cover roughly a third of what was asked, weighted by how telling each
# word is. Below it the guide opens on Home.
_CONFIDENCE_THRESHOLD = 30


def is_generic_help(clean: str) -> bool:
	"""Whether a question asks for help in general and names nothing to look up.

	"help", "how to", "i need some info" open Home. "help me start uno" names
	something, so it is searched like any other question (and still opens Home
	when nothing in the guide matches).
	"""
	terms = query_terms(clean)
	return not terms or all(term in _HELP_TERMS for term in terms)

# Other bots allowed to trigger guide help on a mentioned user's behalf.
# Configured per-deployment via GUIDE_ALLOWED_BOT_IDS (comma-separated ids);
# empty by default so only human mentions trigger the guide.
_ALLOWED_BOT_IDS = {
    int(x) for x in os.getenv("GUIDE_ALLOWED_BOT_IDS", "").split(",") if x.strip().isdigit()
}


def mentions_bot_in_text(content: str, bot_id: int) -> bool:
	"""Whether the bot is mentioned in the message text itself (<@id> or <@!id>)."""
	content = content or ""
	return f"<@{bot_id}>" in content or f"<@!{bot_id}>" in content


class HelpListener(commands.Cog):
	def __init__(self, bot):
		self.bot = bot

	@commands.Cog.listener()
	async def on_message(self, message):
		# Ignore non-allowed bots
		if message.author.bot and message.author.id not in _ALLOWED_BOT_IDS:
			return

		if self.bot.user not in message.mentions:
			return

		# Only a mention actually typed in the message counts. Discord also lists the
		# replied-to author in a reply's mentions whenever the reply pings, so without
		# this every pinging reply to one of the bot's posts (a daily question, a
		# greeting, a guide page) drew a guide answer. Ruled 2026-09-13.
		if not mentions_bot_in_text(message.content, self.bot.user.id):
			return

		# Must be in a guild
		if not message.guild:
			return

		# Settings that could not be read are the defaults, which name no guide channel:
		# stay silent rather than answer outside the channel an admin chose.
		config = await get_config(message.guild.id)
		if getattr(config, "_load_failed", False):
			return

		# Respect the per-guild guide channel restriction. When one is set the
		# guide answers only there and stays completely silent everywhere else -
		# a "wrong channel" reply would defeat the point of restricting it.
		# Unset, empty and 0 (in either the int or the string form storage may
		# round-trip) all mean "anywhere", so normalize to a string first.
		guide_channel_id = str(config.guide.get("channel_id") or "").strip()
		if guide_channel_id and guide_channel_id != "0":
			# A thread under the guide channel counts as inside it - the member
			# is in that channel's context, and a thread has its own id, so the
			# direct comparison alone would silence exactly those members.
			parent_id = getattr(message.channel, "parent_id", None)
			if guide_channel_id != str(message.channel.id) and (
				parent_id is None or guide_channel_id != str(parent_id)
			):
				return

		# Throttle per user to prevent mention spam from hammering search.
		if _on_cooldown(message.guild.id, message.author.id):
			return

		content = message.content.lower().strip()
		guild_id = message.guild.id

		# Who are we helping? That member owns the guide message: only they can
		# click through it, and its {member}/{member_name} placeholders name them.
		if message.author.bot:
			mentioned_users = [m for m in message.mentions if m.id != self.bot.user.id]
			if not mentioned_users:
				return
			member = mentioned_users[0]
		else:
			member = message.author
		user_id = member.id

		# Strip bot mention from content for cleaner search
		clean = content
		for mention_format in [f"<@{self.bot.user.id}>", f"<@!{self.bot.user.id}>"]:
			clean = clean.replace(mention_format, "").strip()

		guild = message.guild
		# This guide message's own Back history; the views below fill it in.
		path: list = []

		async def _post(layout, art=None):
			await post_guide(message.channel, layout, guild_id=guild_id, owner_id=user_id, path=path, art=art)
			from Features.usage_tracking import record_feature
			record_feature(self.bot, guild_id, "guide", "mention")

		try:
			await self._answer(clean, guild_id, user_id, path, guild, member, _post)
		except GuideNotPublished:
			# No published guide: a mention stays silent. (A guide that could not be read
			# raises its own error, which is logged as a failure.)
			return

	async def _answer(self, clean, guild_id, user_id, path, guild, member, _post):
		"""Post the page that answers ``clean``, the question without the mention."""
		if not clean:
			# Just a mention with no query - show how-to-use instructions and tips
			layout = await guide_manager.get_usage_view(guild_id, path, guild=guild, member=member)
			await _post(layout, art=ART_GUIDE_HOME)
			return

		# A question made only of generic help words (or of filler) → guide Home
		# page, checked before search so "help" alone never jumps to a page. A
		# question that also names something is searched (changed 2026-12-19: any
		# help word anywhere used to force Home, so "how do i open a support
		# ticket" never reached the page about tickets).
		if is_generic_help(clean):
			logger.info("Generic help triggered")
			layout = await guide_manager.get_home_view(guild_id, path, guild=guild, member=member)
			await _post(layout)
			return

		# Non-help word (trigger word) - search the guide
		results = await guide_manager.search_content(clean, guild_id, user_id)

		if results and results[0]["score"] >= _CONFIDENCE_THRESHOLD:
			best = results[0]
			logger.info(f"Search match: '{clean}' -> '{best['name']}' (score {best['score']})")
			layout = await guide_manager.get_page_view(guild_id, path, best["page_id"], guild=guild, member=member)
			await _post(layout)
			return

		# No match - open the guide's Home page
		logger.info(f"No matches found for: '{clean}'")
		layout = await guide_manager.get_home_view(guild_id, path, guild=guild, member=member)
		await _post(layout)


async def setup(bot):
	await guide_manager.initialize_database()
	await bot.add_cog(HelpListener(bot))
