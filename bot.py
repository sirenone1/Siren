import os
import discord
from discord.ext import commands

# Bot token from hosting environment
TOKEN = os.getenv("DISCORD_TOKEN")

# Intents
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

# Bot setup
bot = commands.Bot(
    command_prefix="!",
    intents=intents
)


# Bot startup
@bot.event
async def on_ready():
    print(f"Logged in as {bot.user}")
    print("Bot is online!")


# PRO COMMAND
@bot.command(name="pro")
async def pro(ctx, member: discord.Member, role_id: int):

    role = ctx.guild.get_role(role_id)

    if role is None:
        return await ctx.send("❌ Invalid role ID.")

    if role.managed:
        return await ctx.send("❌ This role cannot be assigned.")

    if role >= ctx.guild.me.top_role:
        return await ctx.send("❌ Move the bot's highest role above this role.")

    try:
        await member.add_roles(
            role,
            reason=f"Pro command used by {ctx.author}"
        )

        await ctx.send(
            f"✅ Successfully assigned {role.mention} to {member.mention}!"
        )

    except discord.Forbidden:
        await ctx.send("❌ Bot needs Manage Roles permission.")

    except discord.HTTPException as error:
        await ctx.send(f"❌ Error assigning role: {error}")


# Check token
if not TOKEN:
    raise ValueError("DISCORD_TOKEN environment variable is missing!")


# Run bot
bot.run(TOKEN)
