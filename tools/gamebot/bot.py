import discord 
import os
from dotenv import load_dotenv

class Client(discord.Client):
  async def on_ready(self): 
    print(f'Logged on as {self.user}!')
    
    

intents = discord.Intents.default()
intents.message_content = True 
    
# Loads variables from .env into the environment
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")


client = Client(intents=intents)
client.run(TOKEN)