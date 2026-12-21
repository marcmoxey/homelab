import discord 
import os
from dotenv import load_dotenv
from discord.ext import cammands 
from discord import app_commands 

class Client(discord.Client):
  async def on_ready(self): 
    print(f'Logged on as {self.user}!')
    

# They tell Discord which kinds of events to send your bot.
intents = discord.Intents.default()

    
# Loads variables from .env into the environment
load_dotenv()

# Set the discord token
TOKEN = os.getenv("DISCORD_TOKEN")


client = Client(intents=intents)
client.run(TOKEN)