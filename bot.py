import os
import re
import datetime
import random
import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

# ==========================================
# CONFIGURATION & ROLE / CHANNEL IDS
# ==========================================
MOD_LOG_CHANNEL_ID = 1459690519214162105
TICKET_LOG_CHANNEL_ID = 1579723429215473694

NORMAL_SERVICE_ROLE_ID = 1579678551798710413
PILOT_SERVICE_ROLE_ID = 1579686860152905859
SUPPORT_TEAM_ROLE_ID = 1576421324690296912
STAFF_REVIEWER_ROLE_ID = 1466227468103975094   # Reviewers who get the DM application
ACCEPTED_STAFF_ROLE_ID = 1576421113347579944   # Role granted when accepted

TICKET_CATEGORY_NAME = "TICKETS SERVICE"

# Marvel / Spider-Verse inspired color palette
COLOR_PRIMARY = 0xE23636   # Crimson Red
COLOR_ACCENT = 0x1D4ED8    # Web Blue
COLOR_GOLD = 0xF59E0B      # Cosmic / Aura Gold
COLOR_SUCCESS = 0x10B981   # Emerald
COLOR_DARK = 0x111827      # Symbiote Dark

# Majestic Aura Levels (Message Thresholds & Role Names)
AURA_LEVELS = [
    {"msgs": 100,   "level": 1, "name": "✦ Awakened Spark",       "color": 0x60A5FA},
    {"msgs": 300,   "level": 2, "name": "⚡ Astral Strider",       "color": 0x3B82F6},
    {"msgs": 600,   "level": 3, "name": "🕸️ Crimson Vanguard",     "color": 0xEF4444},
    {"msgs": 1000,  "level": 4, "name": "👑 Sovereign of Siren",   "color": 0xF59E0B},
    {"msgs": 2500,  "level": 5, "name": "🌌 Celestial Paragon",    "color": 0x8B5CF6},
    {"msgs": 5000,  "level": 6, "name": "🔥 Mythic Omni-Entity",   "color": 0xF97316},
]

# ==========================================
# DATABASE SETUP
# ==========================================
DB_PATH = "siren_operator.db"

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                messages INTEGER DEFAULT 0,
                level INTEGER DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS warnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                mod_id INTEGER,
                reason TEXT,
                timestamp TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                channel_id INTEGER PRIMARY KEY,
                ticket_num INTEGER,
                creator_id INTEGER,
                claimed_by INTEGER,
                service_type TEXT,
                roblox_user TEXT,
                details TEXT,
                payment TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS counters (
                name TEXT PRIMARY KEY,
                val INTEGER
            )
        """)
        await db.execute("INSERT OR IGNORE INTO counters (name, val) VALUES ('ticket', 0)")
        
        await db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                val TEXT
            )
        """)
        
        await db.commit()

async def get_next_ticket_number() -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE counters SET val = val + 1 WHERE name = 'ticket'")
        await db.commit()
        async with db.execute("SELECT val FROM counters WHERE name = 'ticket'") as cursor:
            row = await cursor.fetchone()
            return row[0]

# ==========================================
# HELPER: LOGGING ENGINE
# ==========================================
async def send_mod_log(guild: discord.Guild, title: str, fields: list[tuple[str, str]], color=COLOR_PRIMARY):
    channel = guild.get_channel(MOD_LOG_CHANNEL_ID)
    if not channel:
        return
    embed = discord.Embed(
        title=f"🛡️ Siren-Net Dispatch | {title}",
        color=color,
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    for name, value in fields:
        embed.add_field(name=name, value=value, inline=False)
    embed.set_footer(text="Siren Operator • Watching over the multiverse")
    await channel.send(embed=embed)

def parse_duration(duration_str: str) -> datetime.timedelta | None:
    match = re.fullmatch(r"(\d+)([smhd])", duration_str.lower().strip())
    if not match:
        return None
    amount, unit = int(match.group(1)), match.group(2)
    if unit == "s":
        return datetime.timedelta(seconds=amount)
    if unit == "m":
        return datetime.timedelta(minutes=amount)
    if unit == "h":
        return datetime.timedelta(hours=amount)
    if unit == "d":
        return datetime.timedelta(days=amount)
    return None

# ==========================================
# TICKET SYSTEM: MODALS & PERSISTENT VIEWS
# ==========================================


class ServiceRequestModal(discord.ui.Modal):
    def __init__(self, service_type: str):
        super().__init__(title=f"Siren Services — {service_type}")
        self.service_type = service_type

        self.roblox_user = discord.ui.TextInput(
            label="What is your Roblox Username?",
            placeholder="e.g., SpiderHero99",
            required=True,
            max_length=50
        )
        self.service_needed = discord.ui.TextInput(
            label="What exact service do you need?",
            style=discord.TextStyle.paragraph,
            placeholder="Describe the grind, raid, item, or piloting details...",
            required=True,
            max_length=500
        )
        self.payment_offer = discord.ui.TextInput(
            label="What is your payment?",
            placeholder="e.g., 500 Robux, Gamepass, Crypto, In-game items...",
            required=True,
            max_length=150
        )

        self.add_item(self.roblox_user)
        self.add_item(self.service_needed)
        self.add_item(self.payment_offer)

    async def on_submit(self, interaction: discord.Interaction):
        print(f"[SUBMIT CLICKED] user={interaction.user.id} service={self.service_type}")
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

        category = discord.utils.get(guild.categories, name=TICKET_CATEGORY_NAME)
        if not category:
            category = await guild.create_category(TICKET_CATEGORY_NAME)

        ticket_num = await get_next_ticket_number()
        formatted_num = f"{ticket_num:04d}"
        channel_name = f"ticket-no-{formatted_num}"

        ping_role_id = PILOT_SERVICE_ROLE_ID if self.service_type == "Account Piloting" else NORMAL_SERVICE_ROLE_ID
        ping_role = guild.get_role(ping_role_id)

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True, manage_permissions=True)
        }
        if guild.owner:
            overwrites[guild.owner] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        if ping_role:
            overwrites[ping_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        ticket_channel = await guild.create_text_channel(
            name=channel_name,
            category=category,
            overwrites=overwrites,
            topic=f"Ticket #{formatted_num} | Client: {interaction.user} | Type: {self.service_type}"
        )

        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "INSERT INTO tickets (channel_id, ticket_num, creator_id, claimed_by, service_type, roblox_user, details, payment) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ticket_channel.id, ticket_num, interaction.user.id, None, self.service_type, self.roblox_user.value, self.service_needed.value, self.payment_offer.value)
            )
            await db.commit()

        embed = discord.Embed(
            title=f"🕸️ Service Dispatch • Ticket #{formatted_num}",
            description=f"Welcome {interaction.user.mention}! Your signal has been picked up by **Siren Services**.",
            color=COLOR_PRIMARY,
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        embed.add_field(name="⚡ Service Category", value=f"`{self.service_type}`", inline=True)
        embed.add_field(name="🎮 Roblox Username", value=f"`{self.roblox_user.value}`", inline=True)
        embed.add_field(name="💎 Payment Offered", value=f"`{self.payment_offer.value}`", inline=True)
        embed.add_field(name="📋 Mission Details", value=f"```{self.service_needed.value}```", inline=False)
        embed.set_footer(text="A specialist will claim this mission shortly. Use /rename or /close anytime.")

        role_mention = f"<@&{ping_role_id}>" if ping_role else "@here"
        await ticket_channel.send(
            content=f"{interaction.user.mention} | {role_mention}",
            embed=embed,
            view=TicketControlView()
        )

        await interaction.followup.send(
            f"✅ Your service ticket has been spun up: {ticket_channel.mention}",
            ephemeral=True
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        print(f"[SUBMIT ERROR] {type(error).__name__}: {error}")
        msg = f"⚠️ **Submit Failed:** `{type(error).__name__}: {error}`"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
        


    

class TicketControlView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Claim Ticket", style=discord.ButtonStyle.primary, emoji="🕷️", custom_id="siren_claim_ticket")
    async def claim_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT creator_id, claimed_by, service_type FROM tickets WHERE channel_id = ?", (interaction.channel.id,)) as cursor:
                row = await cursor.fetchone()

        if not row:
            return await interaction.response.send_message("❌ This channel isn't registered as an active service ticket.", ephemeral=True)

        creator_id, claimed_by, service_type = row

        if interaction.user.id == creator_id and not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message("🕸️ Easy there, hero! You can't claim your own service request.", ephemeral=True)

        if claimed_by is not None:
            return await interaction.response.send_message(f"⚠️ This ticket is already locked in by <@{claimed_by}>.", ephemeral=True)

        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE tickets SET claimed_by = ? WHERE channel_id = ?", (interaction.user.id, interaction.channel.id))
            await db.commit()

        guild = interaction.guild
        creator = guild.get_member(creator_id)

        new_overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True, manage_permissions=True)
        }
        if creator:
            new_overwrites[creator] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        if guild.owner:
            new_overwrites[guild.owner] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        for r_id in (NORMAL_SERVICE_ROLE_ID, PILOT_SERVICE_ROLE_ID):
            role = guild.get_role(r_id)
            if role:
                new_overwrites[role] = discord.PermissionOverwrite(view_channel=False)

        await interaction.channel.edit(overwrites=new_overwrites)

        button.disabled = True
        button.label = f"Claimed by {interaction.user.display_name}"
        await interaction.message.edit(view=self)

        embed = discord.Embed(
            description=f"🔒 **Mission Locked In!** {interaction.user.mention} has claimed this ticket.\nChannel visibility is now restricted to the client, the assigned specialist, and the Server Owner.",
            color=COLOR_SUCCESS
        )
        await interaction.response.send_message(embed=embed)

class ServiceDropdown(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(
                label="Normal Service",
                description="Standard carries, raids, items, and in-game assistance",
                emoji="⚡",
                value="Normal Service"
            ),
            discord.SelectOption(
                label="Account Piloting",
                description="Trusted grinding, leveling, and progression on your account",
                emoji="🕸️",
                value="Account Piloting"
            )
        ]
        super().__init__(
            placeholder="Select the service you need...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="siren_service_select"
        )

    async def callback(self, interaction: discord.Interaction):
        selected = self.values[0]
        await interaction.response.send_modal(ServiceRequestModal(service_type=selected))


class ServicePanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(ServiceDropdown())


# ==========================================
# VOUCH A SERVICER SYSTEM
# ==========================================
class VouchModal(discord.ui.Modal):
    def __init__(self, target_user: discord.Member | discord.User):
        super().__init__(title=f"Vouch for {target_user.display_name[:32]}")
        self.target_user = target_user

        self.stars = discord.ui.TextInput(
            label="Rating (1 to 5 Stars)",
            placeholder="Type a number from 1 to 5 (e.g., 5)",
            required=True,
            max_length=1
        )
        self.review = discord.ui.TextInput(
            label="What did they do for you?",
            style=discord.TextStyle.paragraph,
            placeholder="Describe the carry, raid, piloting, speed, and service quality...",
            required=True,
            max_length=500
        )

        self.add_item(self.stars)
        self.add_item(self.review)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        if self.target_user.id == interaction.user.id:
            return await interaction.followup.send("🕸️ You can't vouch for yourself!", ephemeral=True)

        raw_stars = self.stars.value.strip()
        if raw_stars not in {"1", "2", "3", "4", "5"}:
            return await interaction.followup.send("❌ Please enter a valid star rating between `1` and `5`.", ephemeral=True)

        star_count = int(raw_stars)
        star_display = "⭐" * star_count

        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT val FROM settings WHERE key = 'vouch_channel'") as cursor:
                row = await cursor.fetchone()

        if not row:
            return await interaction.followup.send("⚠️ Vouch log channel is not set yet! Ask an admin to run `/registervouch`.", ephemeral=True)

        vouch_channel = interaction.guild.get_channel(int(row[0]))
        if not vouch_channel:
            return await interaction.followup.send("⚠️ The registered vouch channel no longer exists. Run `/registervouch` again.", ephemeral=True)

        embed = discord.Embed(
            title="🌟 New Service Vouch Recorded",
            description=f"**Servicer Vouched:** {self.target_user.mention} (`{self.target_user.id}`)\n**Rating:** {star_display} (`{star_count}/5`)",
            color=COLOR_GOLD,
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        embed.set_author(
            name=f"Vouched by {interaction.user.name}",
            icon_url=interaction.user.display_avatar.url
        )
        embed.set_thumbnail(url=self.target_user.display_avatar.url)
        embed.add_field(name="💬 Service Review", value=f"```{self.review.value}```", inline=False)
        embed.set_footer(text="Siren Services • Verified Client Vouch")

        await vouch_channel.send(embed=embed)
        await interaction.followup.send(f"✅ Your {star_count}-star vouch for {self.target_user.mention} has been posted in {vouch_channel.mention}!", ephemeral=True)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        msg = f"⚠️ **Vouch Error:** `{type(error).__name__}: {error}`"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)


class ServicerSelectView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=120)

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="Select the servicer you want to vouch...", min_values=1, max_values=1)
    async def select_servicer(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        target = select.values[0]
        if target.bot:
            return await interaction.response.send_message("🤖 You can't vouch for a bot!", ephemeral=True)
        await interaction.response.send_modal(VouchModal(target_user=target))


class VouchPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Vouch a Servicer", style=discord.ButtonStyle.success, emoji="⭐", custom_id="siren_vouch_btn")
    async def open_vouch(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "🕸️ Select the servicer who helped you below:",
            view=ServicerSelectView(),
            ephemeral=True
        )


@bot.tree.command(name="registervouch", description="Set the channel where client vouches will be uploaded")
@app_commands.checks.has_permissions(administrator=True)
async def registervouch(interaction: discord.Interaction, channel: discord.TextChannel):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO settings (key, val) VALUES ('vouch_channel', ?)", (str(channel.id),))
        await db.commit()
    await interaction.response.send_message(f"✅ Vouch logs will now be posted in {channel.mention}!", ephemeral=True)


@bot.tree.command(name="setup_vouch_panel", description="Post the Vouch a Servicer panel")
@app_commands.checks.has_permissions(administrator=True)
async def setup_vouch_panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="⭐ SIREN SERVICES • CLIENT VOUCHES",
        description=(
            "Happy with your carry, raid, or piloting service?\n"
            "Click **Vouch a Servicer** below, select your specialist, and leave a star rating & review!"
        ),
        color=COLOR_GOLD
    )
    embed.set_footer(text="Siren Operator • Reputation & Trust")
    await interaction.channel.send(embed=embed, view=VouchPanelView())
    await interaction.response.send_message("✅ Vouch Panel deployed!", ephemeral=True)


# ==========================================
# DM STAFF APPLICATION SYSTEM
# ==========================================
STAFF_QUESTIONS = [
    "1️⃣ **What is your Roblox Username and current age?**",
    "2️⃣ **Which role are you applying for?** (Normal Service Helper / Account Pilot / Moderator)",
    "3️⃣ **How many hours per day can you stay active on Siren Services?**",
    "4️⃣ **Do you have past staff, carry, or piloting experience? Share details/vouches.**",
    "5️⃣ **Why should Siren Services choose you over other applicants?**"
]


class DenyReasonModal(discord.ui.Modal, title="Deny Staff Application"):
    def __init__(self, guild_id: int, applicant_id: int, source_message: discord.Message):
        super().__init__()
        self.guild_id = guild_id
        self.applicant_id = applicant_id
        self.source_message = source_message

        self.reason = discord.ui.TextInput(
            label="Reason for Denial",
            style=discord.TextStyle.paragraph,
            placeholder="Explain why the application was denied...",
            required=True,
            max_length=400
        )
        self.add_item(self.reason)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guild = bot.get_guild(self.guild_id)
        applicant = guild.get_member(self.applicant_id) if guild else await bot.fetch_user(self.applicant_id)

        if applicant:
            try:
                deny_embed = discord.Embed(
                    title="❌ Siren Services • Staff Application Update",
                    description=f"Sorry, your staff application for **{guild.name if guild else 'Siren Services'}** was denied.\n\n**Reason:**\n```{self.reason.value}```",
                    color=COLOR_PRIMARY
                )
                await applicant.send(embed=deny_embed)
            except discord.Forbidden:
                pass

        for item in self.source_message.components:
            pass
        disabled_view = StaffReviewView(self.guild_id, self.applicant_id)
        for child in disabled_view.children:
            child.disabled = True
        await self.source_message.edit(content=f"❌ **Denied by {interaction.user}** | Reason: `{self.reason.value}`", view=disabled_view)
        await interaction.followup.send("✅ Denial sent to the applicant.", ephemeral=True)


class StaffReviewView(discord.ui.View):
    def __init__(self, guild_id: int = 0, applicant_id: int = 0):
        super().__init__(timeout=None)
        self.guild_id = guild_id
        self.applicant_id = applicant_id

    def _extract_ids(self, interaction: discord.Interaction):
        if self.guild_id and self.applicant_id:
            return self.guild_id, self.applicant_id
        footer = interaction.message.embeds[0].footer.text if interaction.message.embeds else ""
        parts = dict(item.split(":") for item in footer.split("|") if ":" in item)
        return int(parts.get("guild", 0)), int(parts.get("user", 0))

    @discord.ui.button(label="Accept Apply", style=discord.ButtonStyle.success, emoji="✅", custom_id="siren_staff_accept")
    async def accept_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        guild_id, applicant_id = self._extract_ids(interaction)
        guild = bot.get_guild(guild_id)
        if not guild:
            return await interaction.followup.send("⚠️ Could not locate the server.", ephemeral=True)

        member = guild.get_member(applicant_id)
        staff_role = guild.get_role(ACCEPTED_STAFF_ROLE_ID)
        if not member or not staff_role:
            return await interaction.followup.send("⚠️ Member left the server or role ID `1576421113347579944` was not found.", ephemeral=True)

        try:
            await member.add_roles(staff_role, reason=f"Staff application accepted by {interaction.user}")
        except discord.Forbidden:
            return await interaction.followup.send("❌ Bot lacks permission or role hierarchy to assign role `1576421113347579944`.", ephemeral=True)

        try:
            accept_embed = discord.Embed(
                title="🎉 Siren Services • Application Accepted!",
                description=f"Congratulations {member.mention}! Your staff application for **{guild.name}** has been **accepted** by {interaction.user.mention}.\nYou have been granted the **{staff_role.name}** role!",
                color=COLOR_SUCCESS
            )
            await member.send(embed=accept_embed)
        except discord.Forbidden:
            pass

        for child in self.children:
            child.disabled = True
        await interaction.message.edit(content=f"✅ **Accepted by {interaction.user}**", view=self)
        await interaction.followup.send(f"✅ {member.mention} has been given **{staff_role.name}** and notified in DMs!", ephemeral=True)

    @discord.ui.button(label="Deny Apply", style=discord.ButtonStyle.danger, emoji="❌", custom_id="siren_staff_deny")
    async def deny_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild_id, applicant_id = self._extract_ids(interaction)
        await interaction.response.send_modal(DenyReasonModal(guild_id, applicant_id, interaction.message))


class StaffApplyPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Apply for Staff", style=discord.ButtonStyle.primary, emoji="🕸️", custom_id="siren_dm_staff_apply")
    async def apply_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        user = interaction.user

        try:
            dm = await user.create_dm()
            intro = discord.Embed(
                title="🕷️ Siren Services • Staff Application",
                description=(
                    "Answer the following **5 questions** one by one in this DM.\n"
                    "Type `cancel` anytime to stop. You have 5 minutes per question."
                ),
                color=COLOR_PRIMARY
            )
            await dm.send(embed=intro)
        except discord.Forbidden:
            return await interaction.response.send_message(
                "❌ I couldn't DM you! Enable **Direct Messages** in your Privacy Settings for this server and click again.",
                ephemeral=True
            )

        await interaction.response.send_message("📩 Check your DMs! I have started your staff application.", ephemeral=True)

        answers = []
        def check(m: discord.Message):
            return m.author.id == user.id and isinstance(m.channel, discord.DMChannel)

        for question in STAFF_QUESTIONS:
            await dm.send(question)
            try:
                reply = await bot.wait_for("message", check=check, timeout=300.0)
            except TimeoutError:
                return await dm.send("⌛ Application timed out due to inactivity. Click **Apply for Staff** in the server to try again.")

            if reply.content.strip().lower() == "cancel":
                return await dm.send("🚫 Staff application cancelled.")
            answers.append(reply.content.strip())

        await dm.send("✅ **Application submitted!** Our leadership team will review your answers and DM you with the result.")

        review_embed = discord.Embed(
            title="📋 New Staff Application",
            description=f"**Applicant:** {user.mention} (`{user.name}` | `{user.id}`)\n**Server:** {guild.name}",
            color=COLOR_GOLD,
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        review_embed.set_thumbnail(url=user.display_avatar.url)
        for idx, ans in enumerate(answers, start=1):
            review_embed.add_field(name=f"Question {idx}", value=f"```{ans[:950]}```", inline=False)
        review_embed.set_footer(text=f"guild:{guild.id}|user:{user.id}")

        reviewer_role = guild.get_role(STAFF_REVIEWER_ROLE_ID)
        sent_count = 0
        if reviewer_role:
            for reviewer in reviewer_role.members:
                if reviewer.bot:
                    continue
                try:
                    await reviewer.send(embed=review_embed, view=StaffReviewView(guild.id, user.id))
                    sent_count += 1
                except discord.Forbidden:
                    continue

        if sent_count == 0:
            fallback = guild.get_channel(TICKET_LOG_CHANNEL_ID)
            if fallback:
                await fallback.send(
                    content=f"<@&{STAFF_REVIEWER_ROLE_ID}> (Reviewers had DMs closed, posted here instead)",
                    embed=review_embed,
                    view=StaffReviewView(guild.id, user.id)
                )


@bot.tree.command(name="setup_staff_panel", description="Post the DM Staff Application Panel")
@app_commands.checks.has_permissions(administrator=True)
async def setup_staff_panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="🕸️ SIREN SERVICES • STAFF RECRUITMENT",
        description=(
            "Want to join the **Siren Services** team?\n"
            "Click **Apply for Staff** below — the bot will DM you 5 questions to complete your application!"
        ),
        color=COLOR_PRIMARY
    )
    embed.set_footer(text="Make sure your DMs are open before clicking Apply!")
    await interaction.channel.send(embed=embed, view=StaffApplyPanelView())
    await interaction.response.send_message("✅ Staff Application Panel deployed!", ephemeral=True)
    


# ==========================================
# SUPPORT PANEL (GENERAL HELP)
# ==========================================
class SupportPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Request Support", style=discord.ButtonStyle.danger, emoji="🚨", custom_id="siren_support_btn")
    async def support_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

        category = discord.utils.get(guild.categories, name=TICKET_CATEGORY_NAME)
        if not category:
            category = await guild.create_category(TICKET_CATEGORY_NAME)

        ticket_num = await get_next_ticket_number()
        channel_name = f"ticket-no-{ticket_num:04d}"
        support_role = guild.get_role(SUPPORT_TEAM_ROLE_ID)

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True)
        }
        if guild.owner:
            overwrites[guild.owner] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        if support_role:
            overwrites[support_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        ch = await guild.create_text_channel(name=channel_name, category=category, overwrites=overwrites)

        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "INSERT INTO tickets (channel_id, ticket_num, creator_id, claimed_by, service_type, roblox_user, details, payment) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ch.id, ticket_num, interaction.user.id, None, "General Support", "N/A", "Support Panel Request", "N/A")
            )
            await db.commit()

        embed = discord.Embed(
            title=f"🚨 Siren Support Signal • #{ticket_num:04d}",
            description=f"Hey {interaction.user.mention}, our Support Team has been alerted. Explain what's going on and we'll swing right in.",
            color=COLOR_ACCENT
        )
        await ch.send(content=f"{interaction.user.mention} | <@&{SUPPORT_TEAM_ROLE_ID}>", embed=embed)
        await interaction.followup.send(f"🆘 Support channel opened: {ch.mention}", ephemeral=True)


# ==========================================
# BOT CLASS & EVENTS
# ==========================================
class SirenOperator(commands.Bot):
    def __init__(self):
        intents = discord.Intents.all()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        await init_db()
        self.add_view(ServicePanelView())
        self.add_view(SupportPanelView())
        self.add_view(TicketControlView())
        self.add_view(VouchPanelView())
        self.add_view(StaffApplyPanelView())
        self.add_view(StaffReviewView())
        
        await self.tree.sync()

bot = SirenOperator()

@bot.event
async def on_ready():
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="over Siren Services 🕸️")
    )
    print(f"✅ {bot.user} is online and swinging across {len(bot.guilds)} server(s)!")


# ==========================================
# MAJESTIC AURA LEVELING SYSTEM
# ==========================================
@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    user_id = message.author.id
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO users (user_id, messages, level) VALUES (?, 0, 0)", (user_id,))
        await db.execute("UPDATE users SET messages = messages + 1 WHERE user_id = ?", (user_id,))
        await db.commit()

        async with db.execute("SELECT messages, level FROM users WHERE user_id = ?", (user_id,)) as cursor:
            msg_count, current_lvl = await cursor.fetchone()

    achieved_tier = None
    for tier in AURA_LEVELS:
        if msg_count >= tier["msgs"] and tier["level"] > current_lvl:
            achieved_tier = tier

    if achieved_tier:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET level = ? WHERE user_id = ?", (achieved_tier["level"], user_id))
            await db.commit()

        role = discord.utils.get(message.guild.roles, name=achieved_tier["name"])
        if not role:
            try:
                role = await message.guild.create_role(
                    name=achieved_tier["name"],
                    color=discord.Color(achieved_tier["color"]),
                    hoist=True,
                    reason="Siren Operator Aura Leveling System"
                )
            except discord.Forbidden:
                role = None

        if role:
            try:
                await message.author.add_roles(role, reason="Reached new Aura Tier")
            except discord.Forbidden:
                pass

        embed = discord.Embed(
            title="✨ AURA ASCENSION!",
            description=(
                f"{message.author.mention}'s presence just leveled up!\n\n"
                f"**New Rank:** {achieved_tier['name']}\n"
                f"**Aura Level:** `Level {achieved_tier['level']}` ({msg_count:,} messages)\n"
                f"*Your energy across Siren Services is undeniable.*"
            ),
            color=achieved_tier["color"]
        )
        embed.set_thumbnail(url=message.author.display_avatar.url)
        await message.channel.send(embed=embed)

    await bot.process_commands(message)


@bot.tree.command(name="rank", description="Check your Aura level, message count, and next ascension")
async def rank(interaction: discord.Interaction, member: discord.Member = None):
    target = member or interaction.user
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT messages, level FROM users WHERE user_id = ?", (target.id,)) as cursor:
            row = await cursor.fetchone()

    msgs, lvl = row if row else (0, 0)
    current_title = "Unawakened Citizen"
    next_req = AURA_LEVELS[0]["msgs"]

    for tier in AURA_LEVELS:
        if lvl >= tier["level"]:
            current_title = tier["name"]
        elif msgs < tier["msgs"]:
            next_req = tier["msgs"]
            break
    else:
        next_req = "MAX AURA"

    embed = discord.Embed(
        title=f"🌌 Aura Profile • {target.display_name}",
        color=COLOR_GOLD
    )
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.add_field(name="👑 Current Aura Title", value=f"**{current_title}**", inline=False)
    embed.add_field(name="⚡ Aura Level", value=f"`Level {lvl}`", inline=True)
    embed.add_field(name="💬 Total Messages", value=f"`{msgs:,}`", inline=True)
    embed.add_field(name="🎯 Next Milestone", value=f"`{next_req}`", inline=True)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="leaderboard", description="View the highest Aura entities in Siren Services")
async def leaderboard(interaction: discord.Interaction):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT user_id, messages, level FROM users ORDER BY messages DESC LIMIT 10") as cursor:
            rows = await cursor.fetchall()

    if not rows:
        return await interaction.response.send_message("No aura recorded yet. Start chatting!", ephemeral=True)

    desc = ""
    for idx, (uid, msgs, lvl) in enumerate(rows, start=1):
        medal = "🥇" if idx == 1 else "🥈" if idx == 2 else "🥉" if idx == 3 else f"`#{idx}`"
        desc += f"{medal} <@{uid}> — **Lvl {lvl}** (`{msgs:,}` msgs)\n"

    embed = discord.Embed(
        title="🏆 Siren Services • Aura Leaderboard",
        description=desc,
        color=COLOR_GOLD
    )
    await interaction.response.send_message(embed=embed)


# ==========================================
# TICKET MANAGEMENT COMMANDS (/rename, /close, Panels)
# ==========================================
@bot.tree.command(name="setup_service_panel", description="Post the Siren Services Request Ticket Panel")
@app_commands.checks.has_permissions(administrator=True)
async def setup_service_panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="🕸️ SIREN SERVICES • MISSION DISPATCH",
        description=(
            "Need a carry, raid, or trusted account piloting? Select your service type from the dropdown below to open a private dispatch channel.\n\n"
            "**Available Divisions:**\n"
            "• ⚡ **Normal Service** — Fast in-game help, carries, and items.\n"
            "• 🕷️ **Account Piloting** — Dedicated grinding handled by verified pilots."
        ),
        color=COLOR_PRIMARY
    )
    embed.set_footer(text="Siren Operator • Fast, reliable, multiverse-grade service")
    await interaction.channel.send(embed=embed, view=ServicePanelView())
    await interaction.response.send_message("✅ Service Ticket Panel deployed!", ephemeral=True)


@bot.tree.command(name="setup_support_panel", description="Post the General Support Panel")
@app_commands.checks.has_permissions(administrator=True)
async def setup_support_panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="🚨 SIREN SERVICES • SUPPORT CENTER",
        description=(
            "Got a question, billing issue, or need to speak with our staff?\n"
            "Click the button below to alert our Support Team."
        ),
        color=COLOR_ACCENT
    )
    await interaction.channel.send(embed=embed, view=SupportPanelView())
    await interaction.response.send_message("✅ Support Panel deployed!", ephemeral=True)


@bot.tree.command(name="rename", description="Rename the current ticket channel")
async def rename_ticket(interaction: discord.Interaction, new_name: str):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT ticket_num FROM tickets WHERE channel_id = ?", (interaction.channel.id,)) as cursor:
            row = await cursor.fetchone()

    if not row:
        return await interaction.response.send_message("❌ This command can only be used inside a ticket channel.", ephemeral=True)

    clean_name = re.sub(r"[^a-zA-Z0-9\-]", "-", new_name.lower()).strip("-")
    await interaction.channel.edit(name=clean_name)
    await interaction.response.send_message(f"✏️ Ticket renamed to **{clean_name}** by {interaction.user.mention}.")


@bot.tree.command(name="close", description="Close the current ticket and archive logs with a reason")
async def close_ticket(interaction: discord.Interaction, reason: str):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT ticket_num, creator_id, claimed_by, service_type, roblox_user, payment FROM tickets WHERE channel_id = ?",
            (interaction.channel.id,)
        ) as cursor:
            row = await cursor.fetchone()

    if not row:
        return await interaction.response.send_message("❌ This command can only be used inside an active ticket channel.", ephemeral=True)

    ticket_num, creator_id, claimed_by, service_type, roblox_user, payment = row

    await interaction.response.send_message(f"🔒 Closing ticket `#{ticket_num:04d}` in 3 seconds... Logging report.")

    log_channel = interaction.guild.get_channel(TICKET_LOG_CHANNEL_ID)
    if log_channel:
        log_embed = discord.Embed(
            title=f"📁 Ticket Closed • #{ticket_num:04d}",
            color=COLOR_DARK,
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        log_embed.add_field(name="👤 Client", value=f"<@{creator_id}> (`{creator_id}`)", inline=True)
        log_embed.add_field(name="🕷️ Claimed By", value=f"<@{claimed_by}>" if claimed_by else "`Unclaimed`", inline=True)
        log_embed.add_field(name="🔒 Closed By", value=f"{interaction.user.mention}", inline=True)
        log_embed.add_field(name="⚡ Service Type", value=f"`{service_type}`", inline=True)
        log_embed.add_field(name="🎮 Roblox User", value=f"`{roblox_user}`", inline=True)
        log_embed.add_field(name="💎 Payment", value=f"`{payment}`", inline=True)
        log_embed.add_field(name="📝 Close Reason", value=f"```{reason}```", inline=False)
        await log_channel.send(embed=log_embed)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        await db.commit()

    await discord.utils.sleep_until(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=3))
    await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}: {reason}")


# ==========================================
# MODERATION COMMANDS (ALL LOG TO 1459690519214162105)
# ==========================================
@bot.tree.command(name="ban", description="Ban a member from Siren Services")
@app_commands.checks.has_permissions(ban_members=True)
async def ban(interaction: discord.Interaction, member: discord.Member, reason: str):
    if member.top_role >= interaction.user.top_role and interaction.user != interaction.guild.owner:
        return await interaction.response.send_message("❌ You can't ban someone with an equal or higher role.", ephemeral=True)

    await member.ban(reason=f"{interaction.user}: {reason}")
    await interaction.response.send_message(f"🔨 **{member}** has been exiled from the server. | Reason: `{reason}`")
    await send_mod_log(interaction.guild, "Member Banned", [
        ("Target", f"{member} (`{member.id}`)"),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_PRIMARY)


@bot.tree.command(name="unban", description="Unban a user by their Discord User ID")
@app_commands.checks.has_permissions(ban_members=True)
async def unban(interaction: discord.Interaction, user_id: str, reason: str):
    user = await bot.fetch_user(int(user_id))
    await interaction.guild.unban(user, reason=f"{interaction.user}: {reason}")
    await interaction.response.send_message(f"🕊️ **{user}** has been unbanned. | Reason: `{reason}`")
    await send_mod_log(interaction.guild, "Member Unbanned", [
        ("Target", f"{user} (`{user.id}`)"),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_SUCCESS)


@bot.tree.command(name="kick", description="Kick a member from the server")
@app_commands.checks.has_permissions(kick_members=True)
async def kick(interaction: discord.Interaction, member: discord.Member, reason: str):
    await member.kick(reason=f"{interaction.user}: {reason}")
    await interaction.response.send_message(f"👢 **{member}** was kicked from the server. | Reason: `{reason}`")
    await send_mod_log(interaction.guild, "Member Kicked", [
        ("Target", f"{member} (`{member.id}`)"),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_PRIMARY)


@bot.tree.command(name="mute", description="Timeout/mute a member (e.g. 10m, 2h, 1d)")
@app_commands.checks.has_permissions(moderate_members=True)
async def mute(interaction: discord.Interaction, member: discord.Member, duration: str, reason: str):
    delta = parse_duration(duration)
    if not delta:
        return await interaction.response.send_message("❌ Invalid duration format. Use `10m`, `2h`, `1d`, etc.", ephemeral=True)

    await member.timeout(delta, reason=f"{interaction.user}: {reason}")
    await interaction.response.send_message(f"🕸️ **{member}** has been webbed up (muted) for `{duration}`. | Reason: `{reason}`")
    await send_mod_log(interaction.guild, "Member Muted", [
        ("Target", f"{member} (`{member.id}`)"),
        ("Duration", duration),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_GOLD)


@bot.tree.command(name="unmute", description="Remove timeout/mute from a member")
@app_commands.checks.has_permissions(moderate_members=True)
async def unmute(interaction: discord.Interaction, member: discord.Member, reason: str):
    await member.timeout(None, reason=f"{interaction.user}: {reason}")
    await interaction.response.send_message(f"🔊 **{member}** has been unmuted. | Reason: `{reason}`")
    await send_mod_log(interaction.guild, "Member Unmuted", [
        ("Target", f"{member} (`{member.id}`)"),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_SUCCESS)


@bot.tree.command(name="warn", description="Issue a formal warning to a member")
@app_commands.checks.has_permissions(moderate_members=True)
async def warn(interaction: discord.Interaction, member: discord.Member, reason: str):
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO warnings (user_id, mod_id, reason, timestamp) VALUES (?, ?, ?, ?)",
            (member.id, interaction.user.id, reason, now)
        )
        await db.commit()
        async with db.execute("SELECT COUNT(*) FROM warnings WHERE user_id = ?", (member.id,)) as cursor:
            total_warns = (await cursor.fetchone())[0]

    await interaction.response.send_message(f"⚠️ **{member}** has been warned (Total Warnings: `{total_warns}`). | Reason: `{reason}`")
    await send_mod_log(interaction.guild, "Member Warned", [
        ("Target", f"{member} (`{member.id}`)"),
        ("Total Warnings", str(total_warns)),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_GOLD)


@bot.tree.command(name="unwarn", description="Remove a specific warning ID from a member")
@app_commands.checks.has_permissions(moderate_members=True)
async def unwarn(interaction: discord.Interaction, member: discord.Member, warning_id: int, reason: str):
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM warnings WHERE id = ? AND user_id = ?", (warning_id, member.id))
        await db.commit()
        if cursor.rowcount == 0:
            return await interaction.response.send_message(f"❌ Warning ID `#{warning_id}` not found for {member.mention}.", ephemeral=True)

    await interaction.response.send_message(f"✅ Removed warning `#{warning_id}` from **{member}**. | Reason: `{reason}`")
    await send_mod_log(interaction.guild, "Warning Removed", [
        ("Target", f"{member} (`{member.id}`)"),
        ("Warning ID", f"#{warning_id}"),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_SUCCESS)

@bot.tree.command(name="warnings", description="View all active warnings for a member")
async def warnings(interaction: discord.Interaction, member: discord.Member):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, mod_id, reason, timestamp FROM warnings WHERE user_id = ?", (member.id,)) as cursor:
            rows = await cursor.fetchall()

    if not rows:
        return await interaction.response.send_message(f"✨ **{member}** has a clean record!", ephemeral=True)

    desc = "\n".join([f"**ID #{w_id}** • `{ts}` • By <@{mod_id}>\n> {rsn}" for w_id, mod_id, rsn, ts in rows])
    embed = discord.Embed(title=f"⚠️ Warnings for {member.display_name}", description=desc, color=COLOR_GOLD)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="promo", description="Promote a member by assigning them a role")
@app_commands.checks.has_permissions(manage_roles=True)
async def promo(interaction: discord.Interaction, member: discord.Member, role: discord.Role, reason: str):
    await member.add_roles(role, reason=f"Promoted by {interaction.user}: {reason}")
    embed = discord.Embed(
        title="🎖️ STAFF / RANK PROMOTION",
        description=f"Congrats to {member.mention} on ascending to {role.mention}!\n**Reason:** {reason}",
        color=COLOR_SUCCESS
    )
    await interaction.response.send_message(embed=embed)
    await send_mod_log(interaction.guild, "Member Promoted", [
        ("Target", f"{member} (`{member.id}`)"),
        ("Role Added", role.mention),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_SUCCESS)


@bot.tree.command(name="demote", description="Demote a member by removing a role")
@app_commands.checks.has_permissions(manage_roles=True)
async def demote(interaction: discord.Interaction, member: discord.Member, role: discord.Role, reason: str):
    await member.remove_roles(role, reason=f"Demoted by {interaction.user}: {reason}")
    embed = discord.Embed(
        title="📉 RANK ADJUSTMENT (DEMOTION)",
        description=f"{member.mention} has been removed from {role.mention}.\n**Reason:** {reason}",
        color=COLOR_PRIMARY
    )
    await interaction.response.send_message(embed=embed)
    await send_mod_log(interaction.guild, "Member Demoted", [
        ("Target", f"{member} (`{member.id}`)"),
        ("Role Removed", role.mention),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_PRIMARY)


@bot.tree.command(name="clear", description="Bulk delete messages in the current channel")
@app_commands.checks.has_permissions(manage_messages=True)
async def clear(interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100], reason: str = "Channel cleanup"):
    await interaction.response.defer(ephemeral=True)
    deleted = await interaction.channel.purge(limit=amount)
    await interaction.followup.send(f"🧹 Swept away `{len(deleted)}` messages.", ephemeral=True)
    await send_mod_log(interaction.guild, "Messages Purged", [
        ("Channel", interaction.channel.mention),
        ("Count", str(len(deleted))),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_ACCENT)


@bot.tree.command(name="lock", description="Lock the current channel for regular members")
@app_commands.checks.has_permissions(manage_channels=True)
async def lock(interaction: discord.Interaction, reason: str = "Channel locked by staff"):
    await interaction.channel.set_permissions(interaction.guild.default_role, send_messages=False)
    await interaction.response.send_message(f"🔒 **Channel Locked.** | Reason: `{reason}`")
    await send_mod_log(interaction.guild, "Channel Locked", [
        ("Channel", interaction.channel.mention),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_PRIMARY)


@bot.tree.command(name="unlock", description="Unlock the current channel")
@app_commands.checks.has_permissions(manage_channels=True)
async def unlock(interaction: discord.Interaction, reason: str = "Channel unlocked by staff"):
    await interaction.channel.set_permissions(interaction.guild.default_role, send_messages=True)
    await interaction.response.send_message(f"🔓 **Channel Unlocked.** | Reason: `{reason}`")
    await send_mod_log(interaction.guild, "Channel Unlocked", [
        ("Channel", interaction.channel.mention),
        ("Moderator", f"{interaction.user.mention}"),
        ("Reason", reason)
    ], COLOR_SUCCESS)


# ==========================================
# UTILITY, ANNOUNCEMENT & FUN COMMANDS
# ==========================================
@bot.tree.command(name="say", description="Make Siren Operator broadcast a message inside a sleek embed")
@app_commands.checks.has_permissions(manage_messages=True)
async def say(interaction: discord.Interaction, message: str, title: str = None):
    embed = discord.Embed(
        title=title if title else None,
        description=message,
        color=COLOR_PRIMARY
    )
    embed.set_footer(text=f"Siren Services • Broadcasted by {interaction.user.display_name}")
    await interaction.channel.send(embed=embed)
    await interaction.response.send_message("✅ Broadcast sent!", ephemeral=True)


@bot.tree.command(name="siren_sense", description="Ask the Siren-Sense (8-Ball) a yes/no question")
async def siren_sense(interaction: discord.Interaction, question: str):
    responses = [
        "🕸️ My Siren-Sense is tingling — **100% Yes.**",
        "⚡ All timelines point to **Yes.**",
        "🛡️ Without a doubt, hero.",
        "🌀 The multiverse is hazy right now... ask again later.",
        "🚫 Negative. Abort mission.",
        "🕷️ Odds are slim, tread carefully."
    ]
    embed = discord.Embed(
        title="🕸️ Siren-Sense Prediction",
        description=f"**Question:** {question}\n**Verdict:** {random.choice(responses)}",
        color=COLOR_ACCENT
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="poll", description="Create a quick community poll")
async def poll(interaction: discord.Interaction, question: str):
    embed = discord.Embed(
        title="📊 Siren Community Poll",
        description=question,
        color=COLOR_ACCENT
    )
    embed.set_footer(text=f"Started by {interaction.user.display_name}")
    await interaction.response.send_message(embed=embed)
    msg = await interaction.original_response()
    await msg.add_reaction("👍")
    await msg.add_reaction("👎")


@bot.tree.command(name="userinfo", description="Inspect a member's profile and server join info")
async def userinfo(interaction: discord.Interaction, member: discord.Member = None):
    target = member or interaction.user
    embed = discord.Embed(title=f"🪪 Dossier • {target.display_name}", color=target.color)
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.add_field(name="User ID", value=f"`{target.id}`", inline=True)
    embed.add_field(name="Top Role", value=target.top_role.mention, inline=True)
    embed.add_field(name="Joined Server", value=discord.utils.format_dt(target.joined_at, style="R"), inline=True)
    embed.add_field(name="Account Created", value=discord.utils.format_dt(target.created_at, style="R"), inline=True)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="serverinfo", description="View stats for Siren Services")
async def serverinfo(interaction: discord.Interaction):
    g = interaction.guild
    embed = discord.Embed(title=f"🏙️ {g.name} Overview", color=COLOR_PRIMARY)
    if g.icon:
        embed.set_thumbnail(url=g.icon.url)
    embed.add_field(name="👑 Owner", value=g.owner.mention, inline=True)
    embed.add_field(name="👥 Members", value=f"`{g.member_count}`", inline=True)
    embed.add_field(name="💬 Channels", value=f"`{len(g.channels)}`", inline=True)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="avatar", description="Get a full-size view of a user's avatar")
async def avatar(interaction: discord.Interaction, member: discord.Member = None):
    target = member or interaction.user
    embed = discord.Embed(title=f"🖼️ {target.display_name}'s Avatar", color=COLOR_ACCENT)
    embed.set_image(url=target.display_avatar.url)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="ping", description="Check Siren Operator's response latency")
async def ping(interaction: discord.Interaction):
    ms = round(bot.latency * 1000)
    await interaction.response.send_message(f"🕸️ **Web-Swing Latency:** `{ms}ms` — Systems optimal!")


@bot.tree.command(name="help", description="View all Siren Operator commands")
async def help_cmd(interaction: discord.Interaction):
    embed = discord.Embed(
        title="🕸️ Siren Operator • Command Directory",
        description="Here are all active protocols for **Siren Services**:",
        color=COLOR_PRIMARY
    )
    embed.add_field(
        name="🎫 Tickets & Panels",
        value="`/setup_service_panel` • `/setup_support_panel` • `/rename` • `/close`",
        inline=False
    )
    embed.add_field(
        name="🛡️ Moderation",
        value="`/ban` • `/unban` • `/kick` • `/mute` • `/unmute` • `/warn` • `/unwarn` • `/warnings` • `/promo` • `/demote` • `/clear` • `/lock` • `/unlock`",
        inline=False
    )
    embed.add_field(
        name="✨ Aura Leveling",
        value="`/rank` • `/leaderboard`",
        inline=False
    )
    embed.add_field(
        name="⚡ Utility & Fun",
        value="`/say` • `/siren_sense` • `/poll` • `/userinfo` • `/serverinfo` • `/avatar` • `/ping` • `/help`",
        inline=False
    )
        embed.add_field(
        name="🎫 Tickets, Vouches & Staff",
        value="`/setup_service_panel` • `/setup_support_panel` • `/setup_vouch_panel` • `/registervouch` • `/setup_staff_panel` • `/rename` • `/close`",
        inline=False
    )

    embed.set_footer(text="Siren Operator • Always watching")
    await interaction.response.send_message(embed=embed)
    


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message("🚫 You don't have the clearance level for that command!", ephemeral=True)
    else:
        await interaction.response.send_message(f"⚠️ System glitch: `{error}`", ephemeral=True)


if __name__ == "__main__":
    bot.run(TOKEN)
    
