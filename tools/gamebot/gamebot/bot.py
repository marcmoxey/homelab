from typing import Optional
import os
from dotenv import load_dotenv
import discord
from discord import app_commands
import sys


def need(name):
  value = os.getenv(name) # get .env 
  if not value:
    sys,exit(f"{name} is not set (add it to  .env)")
  return value

# Loads variables from .env into the environment
load_dotenv()

# Set the discord token
TOKEN = need("DISCORD_TOKEN")
GUILD_ID = need("DISCORD_GUILD_ID")


MY_GUILD = discord.Object(id=int(GUILD_ID))  

def main():
  client.run(TOKEN)


class MyClient(discord.Client):
    # Suppress error on the User attribute being None since it fills up later
    user: discord.ClientUser

    def __init__(self, *, intents: discord.Intents):
        super().__init__(intents=intents)
        # A CommandTree is a special type that holds all the application command
        # state required to make it work. This is a separate class because it
        # allows all the extra state to be opt-in.
        # Whenever you want to work with application commands, your tree is used
        # to store and work with them.
        # Note: When using commands.Bot instead of discord.Client, the bot will
        # maintain its own tree instead.
        self.tree = app_commands.CommandTree(self)

    # In this basic example, we just synchronize the app commands to one guild.
    # Instead of specifying a guild to every command, we copy over our global commands instead.
    # By doing so, we don't have to wait up to an hour until they are shown to the end-user.
    async def setup_hook(self):
        # This copies the global commands over to your guild.
        self.tree.copy_global_to(guild=MY_GUILD)
        await self.tree.sync(guild=MY_GUILD)


intents = discord.Intents.default()
client = MyClient(intents=intents)


@client.event
async def on_ready():
    print(f'Logged in as {client.user} (ID: {client.user.id})')
    print('------')


@client.tree.command()
async def ping(interaction: discord.Interaction):
    """Says pong"""
    await interaction.response.send_message('pong')
    
@client.tree.command()
async def status(interaction: discord.Interaction):
  """Says Prominence II — asleep · use /start prominence to wake it"""
  await interaction.response.send_message("Prominence II — asleep · use /start prominence to wake it")



