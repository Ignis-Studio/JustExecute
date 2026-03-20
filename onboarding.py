import json
import os.path

from litellm.utils import return_raw_request

provider = input("Enter the provider of your model(e.g: openai):\n>").strip().lower()
model = input("Enter the name of your model(e.g:gpt-oss-120b):\n>").strip().lower()
raw = input("Enter the nickname of your model if needed(otherwise, leave blank):\n>").strip().lower()
model_name = raw if raw else model
raw = input("Enter the max thinking steps count(default: 20):\n>").strip().lower()
steps = int(raw if raw else 20)
base_url = input("Enter the base url of your model provider server:\n>").strip().lower()
api_key = input("Paste your api key here:\n>").strip().lower()
raw = input("Is it an openai-like model(1) or an anthropic-like model(2)?\nEnter 1 or 2 below(if you're not sure about which one to use, choose 1):\n>")
if raw != "1" and raw != "2": raise ValueError("Invalid selection, ABORTED!")
else: api_type = "openai-completions" if raw == "1" else "anthropic"
raw = input("If needed, enter the specific model's ID below(like openai/gpt-oss-120b).\nLeave blank to generate it automatically:\n>").strip().lower()
model_id = raw if raw else f"{provider}/{model}"
brave_key = input("Enter your Brave Search API Key(used for web searching):\n>").strip().lower()
config = {
  "app": {
    "provider": provider,
    "model": model,
    "max_steps": steps
  },
  provider: {
    "baseUrl": base_url,
    "api": api_type,
    "models": [
      {
        "id": model_id,
        "name": model_name,
        "reasoning": False,
        "input": ["text"],
        "api-token": api_key,
        "cost": {
          "input": 0,
          "output": 0
        },
        "web": {
          "search": {
            "provider": "brave",
            "api_key": brave_key
          }
        },
        "contextWindow": 256000,
        "maxTokens": 8192
      }
    ]
  }
}
print("The current config is like this:")
print(json.dumps(config, indent=4, ensure_ascii=False))
if os.path.exists("config.json"):
    print("There is an existing config in the working directory...")
    selection = input("Is it okay to overwrite it? (Y/n):\n>")
    if selection not in ['Y', 'n']: raise ValueError("Invalid selection, ABORTED!")
    elif selection == "n":
        raise ValueError("Your existing config is preserved.")

with open("config.json", "w", encoding="utf-8") as f:
    json.dump(config, f, indent=4, ensure_ascii=False)
print("Config saved in config.json")

