import asyncio
import io
import json
import os
import re
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands
from fpdf import FPDF

TOKEN = os.getenv("DISCORD_TOKEN", "YOUR_BOT_TOKEN_HERE")
CONFIG_FILE = "siren_config.json"

PROVIDER_ROLE_ID = 1579678551798710413
SUPPORT_ROLE_ID = 1576421324690296912
SERVICE_CATEGORY_NAME = "SERVICE TICKETS"
SUPPORT_CATEGORY_NAME = "SUPPORT TICKETS"
RULES_CHANNEL_URL = "https://discord.com/channels/1459402135182774611/1506440247808888832"

DEFAULT_CONFIG = {
    "vouch_channel_id": None,
    "log_channel_id": None,
    "close_log_channel_id": None,
    "welcomer": {
        "channel_id": None,
        "message": "Welcome {user} to **SIREN SERVICES**! Member #{count}.",
        "allow_links": False,
    },
    "vouches": {},       # user_id_str -> list of vouch dicts
    "giveaways": {},     # message_id_str -> giveaway dict
}


def load_config() -> dict:
    if not os.path.exists(CONFIG_FILE):
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    for k, v in DEFAULT_CONFIG.items():
        if k not in data:
            data[k] = json.loads(json.dumps(v))
    return data


def save_config(data: dict) -> None:
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


config = load_config()

intents = discord.Intents.default()
intents.members = True
intents.message_content = True


class SirenBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="$", intents=intents, help_command=None)

    async def setup_hook(self):
        # Persistent views are registered in Part 2; sync slash commands here
        await self.tree.sync()


bot = SirenBot()


async def send_action_log(guild: discord.Guild, title: str, description: str, actor: discord.abc.User):
    ch_id = config.get("log_channel_id")
    if not ch_id or not guild:
        return
    channel = guild.get_channel(int(ch_id))
    if not channel:
        return
    embed = discord.Embed(
        title=f"📋 {title}",
        description=description,
        color=discord.Color.blurple(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_footer(text=f"Triggered by {actor} ({actor.id})")
    try:
        await channel.send(embed=embed)
    except discord.Forbidden:
        pass


@bot.after_invoke
async def log_prefix_command(ctx: commands.Context):
    if ctx.guild and ctx.command:
        await send_action_log(
            ctx.guild,
            "Command Used",
            f"**Command:** `${ctx.command.qualified_name}`\n**Channel:** {ctx.channel.mention}\n**Input:** `{ctx.message.content[:500]}`",
            ctx.author,
        )


def parse_duration(time_str: str) -> timedelta | None:
    match = re.fullmatch(r"(\d+)\s*([smhdw])", time_str.strip().lower())
    if not match:
        return None
    val = int(match.group(1))
    unit = match.group(2)
    mapping = {
        "s": timedelta(seconds=val),
        "m": timedelta(minutes=val),
        "h": timedelta(hours=val),
        "d": timedelta(days=val),
        "w": timedelta(weeks=val),
    }
    return mapping[unit]


# --- WELCOMER ---

@bot.event
async def on_member_join(member: discord.Member):
    w_cfg = config.get("welcomer", {})
    ch_id = w_cfg.get("channel_id")
    if not ch_id:
        return
    channel = member.guild.get_channel(int(ch_id))
    if not channel:
        return

    raw_msg = w_cfg.get("message", "Welcome {user} to **SIREN SERVICES**!")
    allow_links = w_cfg.get("allow_links", False)

    text = (
        raw_msg.replace("{user}", member.mention)
        .replace("{username}", member.name)
        .replace("{server}", member.guild.name)
        .replace("{count}", str(member.guild.member_count))
    )
    if not allow_links:
        text = re.sub(r"https?://\S+", "[link removed]", text)

    embed = discord.Embed(
        title=f"Welcome to {member.guild.name}!",
        description=text,
        color=discord.Color.teal(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    await channel.send(content=member.mention, embed=embed)


@bot.command(name="welcomer")
@commands.has_permissions(manage_guild=True)
async def welcomer_cmd(ctx: commands.Context, channel: discord.TextChannel, allow_links: str, *, welcome_msg: str):
    """Usage: $welcomer #channel yes/no Welcome {user}!"""
    links_bool = allow_links.lower() in ("yes", "true", "allow", "on", "1")
    config["welcomer"] = {
        "channel_id": channel.id,
        "message": welcome_msg,
        "allow_links": links_bool,
    }
    save_config(config)
    await ctx.send(
        f"✅ Welcomer set to {channel.mention} | **Links Allowed:** `{links_bool}`\n**Message:** {welcome_msg}"
    )


# --- LOGGING & CLOSE LOG REGISTRATION ---

@bot.command(name="logs")
@commands.has_permissions(manage_guild=True)
async def logs_cmd(ctx: commands.Context, channel: discord.TextChannel):
    config["log_channel_id"] = channel.id
    save_config(config)
    await ctx.send(f"✅ Action logs channel set to {channel.mention}.")


@bot.command(name="closeregister")
@commands.has_permissions(manage_guild=True)
async def closeregister_cmd(ctx: commands.Context, channel: discord.TextChannel):
    config["close_log_channel_id"] = channel.id
    save_config(config)
    await ctx.send(f"✅ Ticket close transcripts & reasons will be sent to {channel.mention}.")


# --- MODERATION COMMANDS ---

@bot.command(name="promo")
@commands.has_permissions(manage_roles=True)
async def promo_cmd(ctx: commands.Context, member: discord.Member, role: discord.Role):
    if role >= ctx.guild.me.top_role:
        return await ctx.send("❌ That role is higher than or equal to my highest role.")
    await member.add_roles(role, reason=f"Promoted by {ctx.author}")
    await ctx.send(f"🎉 {member.mention} has been promoted and given {role.mention}!")


@bot.command(name="demo")
@commands.has_permissions(manage_roles=True)
async def demo_cmd(ctx: commands.Context, member: discord.Member, role: discord.Role):
    if role not in member.roles:
        return await ctx.send(f"❌ {member.mention} does not have {role.mention}.")
    await member.remove_roles(role, reason=f"Demoted by {ctx.author}")
    await ctx.send(f"📉 {role.mention} has been removed from {member.mention}.")


@bot.command(name="mute")
@commands.has_permissions(moderate_members=True)
async def mute_cmd(ctx: commands.Context, member: discord.Member, duration: str, *, reason: str = "No reason provided"):
    delta = parse_duration(duration)
    if not delta:
        return await ctx.send("❌ Invalid time format. Use something like `10m`, `2h`, or `1d`.")
    until = datetime.now(timezone.utc) + delta
    await member.timeout(until, reason=f"{reason} (by {ctx.author})")
    await ctx.send(f"🔇 Muted {member.mention} for `{duration}` | **Reason:** {reason}")


@bot.command(name="unmute")
@commands.has_permissions(moderate_members=True)
async def unmute_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "Unmuted"):
    await member.timeout(None, reason=f"{reason} (by {ctx.author})")
    await ctx.send(f"🔊 Unmuted {member.mention} | **Reason:** {reason}")


@bot.command(name="kick")
@commands.has_permissions(kick_members=True)
async def kick_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided"):
    await member.kick(reason=f"{reason} (by {ctx.author})")
    await ctx.send(f"👢 Kicked **{member}** | **Reason:** {reason}")


@bot.command(name="ban")
@commands.has_permissions(ban_members=True)
async def ban_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided"):
    await member.ban(reason=f"{reason} (by {ctx.author})")
    await ctx.send(f"🔨 Banned **{member}** | **Reason:** {reason}")


# --- $say EMBED COMMAND ---

@bot.command(name="say")
@commands.has_permissions(manage_messages=True)
async def say_cmd(ctx: commands.Context, *, message: str):
    embed = discord.Embed(
        description=message,
        color=discord.Color.gold(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_author(name="SIREN SERVICES", icon_url=ctx.guild.icon.url if ctx.guild.icon else None)
    await ctx.message.delete()
    await ctx.send(embed=embed)

# --- HELPER: CATEGORY & TICKET CREATION ---

async def get_or_create_category(guild: discord.Guild, name: str) -> discord.CategoryChannel:
    existing = discord.utils.get(guild.categories, name=name)
    if existing:
        return existing
    return await guild.create_category(name)


async def create_ticket_channel(
    guild: discord.Guild,
    creator: discord.Member,
    category_name: str,
    ticket_prefix: str,
    ping_role_id: int,
    embed: discord.Embed,
) -> discord.TextChannel:
    category = await get_or_create_category(guild, category_name)
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        creator: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
    }
    role = guild.get_role(ping_role_id)
    if role:
        overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

    safe_name = re.sub(r"[^a-z0-9-]", "", creator.name.lower())[:12] or "user"
    channel = await guild.create_text_channel(
        name=f"{ticket_prefix}-{safe_name}",
        category=category,
        overwrites=overwrites,
    )
    ping_text = role.mention if role else f"<@&{ping_role_id}>"
    await channel.send(
        content=f"{creator.mention} | {ping_text}",
        embed=embed,
        view=ClaimControlView(ping_role_id=ping_role_id),
    )
    return channel


class ClaimControlView(discord.ui.View):
    def __init__(self, ping_role_id: int):
        super().__init__(timeout=None)
        self.ping_role_id = ping_role_id
        self.claimed_by_id: int | None = None

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.success, custom_id="siren_claim_btn")
    async def claim_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        role = interaction.guild.get_role(self.ping_role_id)
        has_staff_role = (role in member.roles) if role else False
        if not (has_staff_role or member.guild_permissions.administrator):
            return await interaction.response.send_message("❌ Only authorized staff can claim this ticket.", ephemeral=True)

        if self.claimed_by_id is not None:
            claimer = interaction.guild.get_member(self.claimed_by_id)
            name = claimer.mention if claimer else f"<@{self.claimed_by_id}>"
            return await interaction.response.send_message(f"❌ Already claimed by {name}.", ephemeral=True)

        self.claimed_by_id = member.id
        await interaction.response.send_message(f"✅ Ticket claimed by {member.mention}.")
        await send_action_log(
            interaction.guild,
            "Ticket Claimed",
            f"**Channel:** {interaction.channel.mention}\n**Claimed By:** {member.mention}",
            member,
        )

    @discord.ui.button(label="Unclaim", style=discord.ButtonStyle.secondary, custom_id="siren_unclaim_btn")
    async def unclaim_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.claimed_by_id != interaction.user.id and not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message("❌ Only the person who claimed this ticket can unclaim it.", ephemeral=True)
        if self.claimed_by_id is None:
            return await interaction.response.send_message("❌ This ticket is not currently claimed.", ephemeral=True)

        self.claimed_by_id = None
        await interaction.response.send_message(f"🔓 Ticket unclaimed by {interaction.user.mention}.")
        await send_action_log(
            interaction.guild,
            "Ticket Unclaimed",
            f"**Channel:** {interaction.channel.mention}\n**Unclaimed By:** {interaction.user.mention}",
            interaction.user,
        )


# --- SERVICE TICKET MODAL & PANEL ---

class ServiceOrderModal(discord.ui.Modal):
    def __init__(self, service_type: str):
        super().__init__(title=f"{service_type} Form")
        self.service_type = service_type
        self.roblox_user = discord.ui.TextInput(label="Roblox Username", required=True, max_length=100)
        self.service_needed = discord.ui.TextInput(label="Service Needed", style=discord.TextStyle.paragraph, required=True, max_length=500)
        self.offer_payment = discord.ui.TextInput(label="Offer/Payment", required=True, max_length=200)
        self.add_item(self.roblox_user)
        self.add_item(self.service_needed)
        self.add_item(self.offer_payment)

    async def on_submit(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title=f"🎟️ {self.service_type}",
            color=discord.Color.gold(),
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(name="Opened By", value=interaction.user.mention, inline=False)
        embed.add_field(name="Roblox Username", value=self.roblox_user.value, inline=True)
        embed.add_field(name="Offer/Payment", value=self.offer_payment.value, inline=True)
        embed.add_field(name="Service Needed", value=self.service_needed.value, inline=False)

        ch = await create_ticket_channel(
            guild=interaction.guild,
            creator=interaction.user,
            category_name=SERVICE_CATEGORY_NAME,
            ticket_prefix="service",
            ping_role_id=PROVIDER_ROLE_ID,
            embed=embed,
        )
        await interaction.response.send_message(f"✅ Service ticket opened: {ch.mention}", ephemeral=True)


class TicketTypeButtons(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🏆 Bounty Service", style=discord.ButtonStyle.primary, custom_id="btn_bounty")
    async def bounty_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ServiceOrderModal("Bounty Service"))

    @discord.ui.button(label="⚔️ Raid Service", style=discord.ButtonStyle.primary, custom_id="btn_raid")
    async def raid_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ServiceOrderModal("Raid Service"))

    @discord.ui.button(label="🪽 Trial Service", style=discord.ButtonStyle.primary, custom_id="btn_trial")
    async def trial_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ServiceOrderModal("Trial Service"))

    @discord.ui.button(label="🚨 Report Staff", style=discord.ButtonStyle.danger, custom_id="btn_report_staff")
    async def report_staff_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ServiceOrderModal("Report Staff"))


@bot.tree.command(name="ticket", description="Open a SIREN SERVICES ticket")
async def slash_ticket(interaction: discord.Interaction):
    embed = discord.Embed(
        title="🎟️ SIREN SERVICES — Ticket Menu",
        description="Select the service or report option below to fill out your request form.",
        color=discord.Color.blue(),
    )
    await interaction.response.send_message(embed=embed, view=TicketTypeButtons(), ephemeral=True)


class RequestServiceButtonView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Request Service", style=discord.ButtonStyle.success, custom_id="siren_request_service_btn")
    async def request_service(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ServiceOrderModal("Service Request"))


@bot.command(name="servicepanel")
@commands.has_permissions(manage_guild=True)
async def servicepanel_cmd(ctx: commands.Context):
    embed = discord.Embed(
        title="🛡️ SIREN SERVICES — Service Panel",
        description=(
            "**Basic Rules:**\n"
            "• Follow all server and Roblox rules.\n"
            "• Provide accurate details and payment info.\n"
            "• Do not ping staff repeatedly after claiming.\n\n"
            f"📌 Please read our rules channel before opening a ticket: {RULES_CHANNEL_URL}"
        ),
        color=discord.Color.dark_blue(),
    )
    await ctx.send(embed=embed, view=RequestServiceButtonView())


# --- SUPPORT PANEL ---

class SupportReportModal(discord.ui.Modal, title="Support Request Form"):
    whom_reporting = discord.ui.TextInput(label="Whom are you reporting / contacting about?", required=True, max_length=150)
    why_reporting = discord.ui.TextInput(label="Why / Details", style=discord.TextStyle.paragraph, required=True, max_length=600)

    async def on_submit(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="🆘 Support Ticket",
            color=discord.Color.orange(),
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(name="Opened By", value=interaction.user.mention, inline=False)
        embed.add_field(name="Whom", value=self.whom_reporting.value, inline=False)
        embed.add_field(name="Why / Details", value=self.why_reporting.value, inline=False)

        ch = await create_ticket_channel(
            guild=interaction.guild,
            creator=interaction.user,
            category_name=SUPPORT_CATEGORY_NAME,
            ticket_prefix="support",
            ping_role_id=SUPPORT_ROLE_ID,
            embed=embed,
        )
        await interaction.response.send_message(f"✅ Support ticket created: {ch.mention}", ephemeral=True)


class SupportButtonView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Request Support", style=discord.ButtonStyle.danger, custom_id="siren_support_btn")
    async def open_support(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SupportReportModal())


@bot.command(name="supportpanel")
@commands.has_permissions(manage_guild=True)
async def supportpanel_cmd(ctx: commands.Context):
    embed = discord.Embed(
        title="🆘 SIREN SERVICES — Support Panel",
        description="Click **Request Support** below to submit a report or support request.",
        color=discord.Color.red(),
    )
    await ctx.send(embed=embed, view=SupportButtonView())


# --- VOUCH SYSTEM ---

class VouchReviewModal(discord.ui.Modal, title="Submit Vouch"):
    def __init__(self, target_member: discord.Member):
        super().__init__()
        self.target_member = target_member
        self.review_input = discord.ui.TextInput(
            label=f"Write your vouch for {target_member.display_name}",
            style=discord.TextStyle.paragraph,
            required=True,
            max_length=800,
        )
        self.add_item(self.review_input)

    async def on_submit(self, interaction: discord.Interaction):
        target_id = str(self.target_member.id)
        vouches_map = config.setdefault("vouches", {})
        user_vouches = vouches_map.setdefault(target_id, [])

        entry = {
            "author_id": interaction.user.id,
            "author_name": str(interaction.user),
            "author_avatar": interaction.user.display_avatar.url,
            "review": self.review_input.value,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        user_vouches.append(entry)
        save_config(config)

        await interaction.response.send_message(
            f"✅ Vouch submitted for {self.target_member.mention}! Total vouches: **{len(user_vouches)}**.",
            ephemeral=True,
        )

        vouch_ch_id = config.get("vouch_channel_id")
        if vouch_ch_id:
            vouch_ch = interaction.guild.get_channel(int(vouch_ch_id))
            if vouch_ch:
                embed = discord.Embed(
                    title="🌟 New Service Vouch",
                    description=self.review_input.value,
                    color=discord.Color.green(),
                    timestamp=datetime.now(timezone.utc),
                )
                embed.set_author(name=f"From: {interaction.user}", icon_url=interaction.user.display_avatar.url)
                embed.set_thumbnail(url=self.target_member.display_avatar.url)
                embed.add_field(name="Servicer", value=f"{self.target_member.mention} (`{self.target_member}`)", inline=True)
                embed.add_field(name="Vouch #", value=str(len(user_vouches)), inline=True)
                await vouch_ch.send(embed=embed)


class ServicerSelectView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=120)
        select = discord.ui.UserSelect(placeholder="Search and select the servicer to vouch...", min_values=1, max_values=1)
        select.callback = self.on_select
        self.add_item(select)

    async def on_select(self, interaction: discord.Interaction):
        selected_user = self.children[0].values[0]
        member = interaction.guild.get_member(selected_user.id) or selected_user
        await interaction.response.send_modal(VouchReviewModal(member))


class RegisterVouchButtonView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Vouch a Person", style=discord.ButtonStyle.success, custom_id="siren_vouch_person_btn")
    async def vouch_person(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Select the person you want to vouch:", view=ServicerSelectView(), ephemeral=True)


@bot.command(name="registervouch")
async def registervouch_cmd(ctx: commands.Context):
    embed = discord.Embed(
        title="🌟 SIREN SERVICES — Vouch System",
        description="Click **Vouch a Person**, pick a member from the dropdown, and write your review.",
        color=discord.Color.green(),
    )
    await ctx.send(embed=embed, view=RegisterVouchButtonView())


@bot.command(name="showvouches")
@commands.has_permissions(manage_guild=True)
async def showvouches_cmd(ctx: commands.Context, channel: discord.TextChannel):
    config["vouch_channel_id"] = channel.id
    save_config(config)
    await ctx.send(f"✅ Registered vouches will now be deployed to {channel.mention}.")


@bot.command(name="myvouches")
async def myvouches_cmd(ctx: commands.Context, member: discord.Member | None = None):
    target = member or ctx.author
    count = len(config.get("vouches", {}).get(str(target.id), []))
    await ctx.send(f"🌟 {target.mention} has **{count}** registered vouch(es).")


# --- GIVEAWAY SYSTEM ---

class GiveawayView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Register", style=discord.ButtonStyle.success, custom_id="siren_gw_register")
    async def register_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        gw = config.get("giveaways", {}).get(str(interaction.message.id))
        if not gw or gw.get("ended"):
            return await interaction.response.send_message("❌ This giveaway has already ended.", ephemeral=True)

        uid = interaction.user.id
        participants = gw.setdefault("participants", [])
        if uid in participants:
            return await interaction.response.send_message("ℹ️ You are already registered in this giveaway.", ephemeral=True)

        participants.append(uid)
        save_config(config)
        await interaction.response.send_message("✅ You are registered for the giveaway!", ephemeral=True)

    @discord.ui.button(label="Participants", style=discord.ButtonStyle.secondary, custom_id="siren_gw_participants")
    async def participants_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        gw = config.get("giveaways", {}).get(str(interaction.message.id))
        if not gw:
            return await interaction.response.send_message("❌ Giveaway data not found.", ephemeral=True)

        pids = gw.get("participants", [])
        if not pids:
            return await interaction.response.send_message("👥 No participants registered yet.", ephemeral=True)

        mentions = [f"<@{pid}>" for pid in pids[:40]]
        extra = f"\n...and {len(pids) - 40} more." if len(pids) > 40 else ""
        await interaction.response.send_message(
            f"👥 **Participants ({len(pids)}):**\n" + ", ".join(mentions) + extra,
            ephemeral=True,
        )


async def run_giveaway_timer(channel_id: int, message_id: int, seconds: int, prize: str, host: discord.abc.User):
    await asyncio.sleep(seconds)
    gw = config.get("giveaways", {}).get(str(message_id))
    if not gw or gw.get("ended"):
        return
    gw["ended"] = True
    save_config(config)

    channel = bot.get_channel(channel_id)
    if not channel:
        return

    pids = gw.get("participants", [])
    if not pids:
        await channel.send(f"🎉 Giveaway for **{prize}** ended, but no one registered.")
        return

    import random
    winner_id = random.choice(pids)
    await channel.send(f"🎉 **Giveaway Ended!** Prize: **{prize}**\n🏆 Winner: <@{winner_id}> (Hosted by {host.mention})")


@bot.command(name="hostgiveaway")
@commands.has_permissions(manage_guild=True)
async def hostgiveaway_cmd(ctx: commands.Context, duration: str, *, prize: str):
    """Attach an image and run: $hostgiveaway 1h Nitro / Prize Name"""
    delta = parse_duration(duration)
    if not delta:
        return await ctx.send("❌ Invalid time format. Use `1h`, `1d`, `30m`, etc.")
    if not ctx.message.attachments:
        return await ctx.send("❌ Please attach a photo for the giveaway.")

    attachment = ctx.message.attachments[0]
    embed = discord.Embed(
        title=f"🎁 GIVEAWAY: {prize}",
        description=(
            f"**Hosted By:** {ctx.author.mention}\n"
            f"**Duration:** `{duration}`\n"
            "Click **Register** to enter or **Participants** to view entries!"
        ),
        color=discord.Color.purple(),
        timestamp=datetime.now(timezone.utc) + delta,
    )
    embed.set_image(url=attachment.url)
    embed.set_footer(text="Ends at")

    gw_msg = await ctx.send(embed=embed, view=GiveawayView())
    config.setdefault("giveaways", {})[str(gw_msg.id)] = {
        "prize": prize,
        "participants": [],
        "ended": False,
    }
    save_config(config)
    asyncio.create_task(run_giveaway_timer(ctx.channel.id, gw_msg.id, int(delta.total_seconds()), prize, ctx.author))


# --- $close WITH REASON & PDF TRANSCRIPT ---

def build_transcript_pdf(channel_name: str, closer: str, reason: str, messages: list[discord.Message]) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, f"SIREN SERVICES - Ticket Transcript: #{channel_name}", ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Closed By: {closer}", ln=True)
    pdf.multi_cell(0, 6, f"Reason: {reason}")
    pdf.ln(4)

    pdf.set_font("Helvetica", "", 9)
    for msg in reversed(messages):
        ts = msg.created_at.strftime("%Y-%m-%d %H:%M UTC")
        author = str(msg.author).encode("latin-1", "replace").decode("latin-1")
        content = (msg.content or "[Embed / Attachment]").encode("latin-1", "replace").decode("latin-1")
        line = f"[{ts}] {author}: {content}"
        pdf.multi_cell(0, 5, line)

    out = pdf.output()
    return bytes(out) if isinstance(out, (bytes, bytearray)) else out.encode("latin-1")


@bot.command(name="close")
async def close_cmd(ctx: commands.Context, *, reason: str | None = None):
    if not reason:
        await ctx.send("❓ Please enter the reason for closing this ticket:")
        try:
            reply = await bot.wait_for(
                "message",
                check=lambda m: m.author == ctx.author and m.channel == ctx.channel,
                timeout=60.0,
            )
            reason = reply.content.strip()
        except asyncio.TimeoutError:
            return await ctx.send("⌛ Timed out waiting for a close reason.")

    msgs = [m async for m in ctx.channel.history(limit=300)]
    pdf_bytes = build_transcript_pdf(ctx.channel.name, str(ctx.author), reason, msgs)

    # Identify ticket creator if present in overwrites
    ticket_creator: discord.Member | None = None
    for target, perms in ctx.channel.overwrites.items():
        if isinstance(target, discord.Member) and not target.bot and perms.view_channel:
            ticket_creator = target
            break

    if ticket_creator:
        try:
            await ticket_creator.send(
                content=f"🔒 Your ticket **`#{ctx.channel.name}`** in **SIREN SERVICES** was closed.\n**Reason:** {reason}",
                file=discord.File(io.BytesIO(pdf_bytes), filename=f"{ctx.channel.name}-transcript.pdf"),
            )
        except discord.Forbidden:
            pass

    close_log_id = config.get("close_log_channel_id")
    if close_log_id:
        close_ch = ctx.guild.get_channel(int(close_log_id))
        if close_ch:
            embed = discord.Embed(
                title="🔒 Ticket Closed",
                color=discord.Color.red(),
                timestamp=datetime.now(timezone.utc),
            )
            embed.add_field(name="Ticket", value=f"`#{ctx.channel.name}`", inline=True)
            embed.add_field(name="Closed By", value=ctx.author.mention, inline=True)
            embed.add_field(name="Reason", value=reason, inline=False)
            await close_ch.send(
                embed=embed,
                file=discord.File(io.BytesIO(pdf_bytes), filename=f"{ctx.channel.name}-transcript.pdf"),
            )

    await ctx.send(f"🔒 Closing ticket in 3 seconds... **Reason:** {reason}")
    await asyncio.sleep(3)
    await ctx.channel.delete(reason=f"Closed by {ctx.author}: {reason}")


@bot.command(name="pro")
async def pro(ctx, member: discord.Member, role_id: int):
    role = ctx.guild.get_role(role_id)

    if role is None:
        return await ctx.send("❌ Invalid role ID.")

    if role >= ctx.guild.me.top_role or role.managed:
        return await ctx.send("❌ My highest role must be above that role.")

    try:
        await member.add_roles(role, reason=f"Used by {ctx.author}")
        await ctx.send(f"✅ {role.mention} given to {member.mention}!")

    except discord.Forbidden:
        await ctx.send("❌ I don't have permission to give this role.")

    except discord.HTTPException:
        await ctx.send("❌ Failed to give role.")


@bot.event
async def on_ready():
    bot.add_view(ClaimControlView(PROVIDER_ROLE_ID))
    bot.add_view(TicketTypeButtons())
    bot.add_view(RequestServiceButtonView())
    bot.add_view(SupportButtonView())
    bot.add_view(RegisterVouchButtonView())
    bot.add_view(GiveawayView())
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")


if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN is not set in the host environment.")
    bot.run(TOKEN)
  
  
