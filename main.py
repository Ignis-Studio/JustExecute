import asyncio
import json
import os

import httpx
from litellm import acompletion


def load_json_file(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


async def web_search(query: str, api_key: str):
    print(f"\n[Web Search] Searching for: {query}")

    if not api_key:
        return [{"error": "Brave API key is not configured"}]

    url = "https://api.search.brave.com/res/v1/web/search"
    headers = {
        "Accept": "application/json",
        "X-Subscription-Token": api_key,
    }
    params = {"q": query}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url, headers=headers, params=params)
            response.raise_for_status()
            data = response.json()

        results = []
        for item in data.get("web", {}).get("results", [])[:5]:
            results.append(
                {
                    "title": item.get("title"),
                    "snippet": item.get("description"),
                    "url": item.get("url"),
                }
            )

        return results if results else [{"message": "No relevant results found"}]
    except Exception as e:
        return [{"error": f"Search request failed: {str(e)}"}]


prompts = load_json_file("./prompts.json")
function_prompts = prompts.get("functions", {})

tools_schema = [
    {
        "type": "function",
        "function": {
            "name": "execute_commands",
            "description": function_prompts.get("execute_commands"),
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["bash", "cmd", "pwsh"]},
                    "command": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["type", "command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": function_prompts.get("web_search"),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The keywords or phrases to search for",
                    }
                },
                "required": ["query"],
            },
        },
    },
]


async def execute_commands(type: str, command: list):
    results = []
    print(f"\n[Tool] Running {len(command)} command(s) in {type}")

    blocked_commands = {
        "bash",
        "sh",
        "zsh",
        "fish",
        "ksh",
        "tcsh",
        "csh",
        "pwsh",
        "powershell",
        "cmd",
        "command.com",
        "conhost",
        "python",
        "python3",
        "ipython",
        "node",
        "deno",
        "bun",
        "top",
        "htop",
        "nano",
        "vim",
        "vi",
        "emacs",
        "less",
        "more",
        "exit",
        "quit",
        ":q",
        "logout",
    }

    for cmd in command:
        cmd_stripped = (cmd or "").strip()
        if not cmd_stripped:
            results.append({"cmd": cmd, "error": "Empty command"})
            continue

        first_word = cmd_stripped.split(maxsplit=1)[0].lower().rstrip(";")
        if first_word in blocked_commands:
            results.append(
                {
                    "cmd": cmd,
                    "error": f"Blocked potentially interactive command: {first_word}",
                }
            )
            print(f"  > Blocked: {cmd}")
            continue

        print(f"  > Running: {cmd}")
        try:
            if type == "bash":
                proc = await asyncio.create_subprocess_shell(
                    cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            elif type == "cmd":
                proc = await asyncio.create_subprocess_shell(
                    f"cmd.exe /c {cmd}",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            elif type == "pwsh":
                executable = "pwsh" if os.name != "nt" else "powershell"
                proc = await asyncio.create_subprocess_shell(
                    f"{executable} -Command {cmd}",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            else:
                results.append({"error": f"Unsupported shell type: {type}"})
                continue

            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30.0)
            except asyncio.TimeoutError:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    proc.kill()
                results.append({"cmd": cmd, "error": "Command timed out after 30 seconds"})
                continue

            results.append(
                {
                    "cmd": cmd,
                    "stdout": stdout.decode("utf-8", errors="ignore").strip()[:1000],
                    "stderr": stderr.decode("utf-8", errors="ignore").strip()[:1000],
                    "returncode": proc.returncode,
                }
            )
        except Exception as e:
            results.append({"cmd": cmd, "error": str(e)})

    return results


async def run_async_agent(user_request: str, model_config: dict, max_steps: int = 5):
    if not model_config:
        return

    messages = [
        {"role": "system", "content": "You are an advanced terminal assistant. Use tools to complete the user goal."},
        {"role": "user", "content": user_request},
    ]

    litellm_model_name = f"openai/{model_config['model_id']}"
    brave_api_key = model_config.get("web_search", {}).get("apiKey")

    for step in range(max_steps):
        print(f"\n--- Step {step + 1}/{max_steps} ---")

        response = await acompletion(
            model=litellm_model_name,
            api_base=model_config["base_url"],
            api_key=model_config["api_key"],
            max_tokens=model_config["max_tokens"],
            messages=messages,
            tools=tools_schema,
            tool_choice="auto",
        )

        response_message = response.choices[0].message
        messages.append(response_message.model_dump(exclude_none=True))

        if response_message.tool_calls:
            for tool_call in response_message.tool_calls:
                args = json.loads(tool_call.function.arguments)

                if tool_call.function.name == "execute_commands":
                    results = await execute_commands(args.get("type"), args.get("command"))
                elif tool_call.function.name == "web_search":
                    results = await web_search(args.get("query"), brave_api_key)
                else:
                    results = [{"error": f"Unknown tool: {tool_call.function.name}"}]

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "name": tool_call.function.name,
                        "content": json.dumps(results, ensure_ascii=False),
                    }
                )
            continue

        print("\n[Final Answer]", response_message.content)
        return


def load_app_config(config_path: str = "config.json"):
    try:
        return load_json_file(config_path)
    except FileNotFoundError:
        print(f"Config file not found: {config_path}")
        return None
    except Exception as e:
        print(f"Failed to load config: {e}")
        return None


def load_model_config(config_path: str = "config.json"):
    try:
        config_data = load_app_config(config_path)
        if not config_data:
            return None

        app_config = config_data.get("app", {})
        provider_name = app_config.get("provider")
        target_model_id = app_config.get("model")

        if not provider_name:
            raise ValueError("Missing config: app.provider")
        if not target_model_id:
            raise ValueError("Missing config: app.model")

        provider_config = config_data.get(provider_name)
        if not provider_config:
            raise ValueError(f"Provider not found: {provider_name}")

        for model in provider_config.get("models", []):
            if model.get("id") == target_model_id:
                return {
                    "base_url": provider_config.get("baseUrl"),
                    "api_type": provider_config.get("api"),
                    "model_id": model.get("id"),
                    "api_key": model.get("api-token"),
                    "max_tokens": model.get("maxTokens"),
                    "web_search": model.get("web", {}).get("search", {}),
                    "app": app_config,
                }

        raise ValueError(f"Model not found under {provider_name}: {target_model_id}")
    except Exception as e:
        print(f"Failed to load model config: {e}")
        return None


if __name__ == "__main__":
    my_config = load_model_config()

    if my_config:
        app_config = my_config.get("app", {})
        asyncio.run(
            run_async_agent(
                app_config.get("user_request", "Run the default task."),
                my_config,
                max_steps=app_config.get("max_steps", 20),
            )
        )
    else:
        print("Unable to load model config, exiting.")
