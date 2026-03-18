import json
from litellm import acompletion
import httpx
import asyncio
import os


async def web_search(query: str, api_key: str):
    """
    [2026 异步版] 使用 Brave Search API 搜索网络
    """
    print(f"\n[🌐 网页搜索] AI 正在异步查找: {query}")

    if not api_key:
        return [{"error": "未配置 Brave API Key"}]

    url = "https://api.search.brave.com/res/v1/web/search"
    headers = {
        "Accept": "application/json",
        "X-Subscription-Token": api_key
    }
    params = {"q": query}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url, headers=headers, params=params)
            response.raise_for_status()
            data = response.json()

        results = []
        if "web" in data and "results" in data["web"]:
            for item in data["web"]["results"][:5]:
                results.append({
                    "title": item.get("title"),
                    "snippet": item.get("description"),
                    "url": item.get("url")
                })

        return results if results else [{"message": "未找到相关结果"}]

    except Exception as e:
        return [{"error": f"搜索请求失败: {str(e)}"}]

with open("./prompts.json") as f:
    prompts = json.load(f)
    function_prompts = prompts.get("functions")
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
                    "command": {"type": "array", "items": {"type": "string"}}
                },
                "required": ["type", "command"]
            }
        }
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
                        "description": "The keywords or phrases to search for"
                    }
                },
                "required": ["query"]
            }
        }
    }
]


async def execute_commands(type: str, command: list):
    """
    [2026 异步版] 不阻塞事件循环的终端命令执行 + 安全防护
    """
    results = []
    print(f"\n[🔧 工具执行] 准备在 {type} 环境中异步执行 {len(command)} 条命令...")

    # 黑名单：單獨執行會進入交互模式或長期掛起的命令（不分大小寫）
    blocked_commands = {
        "bash", "sh", "zsh", "fish", "ksh", "tcsh", "csh",
        "pwsh", "powershell", "cmd", "command.com", "conhost",
        "python", "python3", "ipython", "node", "deno", "bun",
        "top", "htop", "nano", "vim", "vi", "emacs", "less", "more",
        "exit", "quit", ":q", "logout"
    }

    for cmd in command:
        cmd_stripped = (cmd or "").strip()
        if not cmd_stripped:
            results.append({"cmd": cmd, "error": "空命令，已跳过"})
            continue

        # 取出第一個詞來判斷是否為危險命令
        first_word = cmd_stripped.split(maxsplit=1)[0].lower().rstrip(';')

        if first_word in blocked_commands:
            results.append({
                "cmd": cmd,
                "error": f"出于安全考虑，已阻止执行可能导致进程挂起的交互式命令：'{first_word}'"
            })
            print(f"  > 安全拦截: {cmd}")
            continue

        print(f"  > 正在执行: {cmd}")
        try:
            if type == "bash":
                proc = await asyncio.create_subprocess_shell(
                    cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
            elif type == "cmd":
                proc = await asyncio.create_subprocess_shell(
                    f"cmd.exe /c {cmd}",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
            elif type == "pwsh":
                executable = "pwsh" if os.name != 'nt' else "powershell"
                proc = await asyncio.create_subprocess_shell(
                    f"{executable} -Command {cmd}",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
            else:
                results.append({"error": f"不支持的 shell 类型: {type}"})
                continue

            # 加上超时保护（建议值可依需求调整）
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30.0)
            except asyncio.TimeoutError:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    proc.kill()
                results.append({
                    "cmd": cmd,
                    "error": "命令执行超时（30秒）已被终止"
                })
                continue

            results.append({
                "cmd": cmd,
                "stdout": stdout.decode('utf-8', errors='ignore').strip()[:1000],
                "stderr": stderr.decode('utf-8', errors='ignore').strip()[:1000],
                "returncode": proc.returncode
            })

        except Exception as e:
            results.append({"cmd": cmd, "error": str(e)})

    return results


async def run_async_agent(user_request: str, model_config: dict, max_steps: int = 5):
    if not model_config:
        return

    messages = [
        {"role": "system", "content": "你是一个高级终端助手。请利用工具完成用户目标。"},
        {"role": "user", "content": user_request}
    ]

    litellm_model_name = f"openai/{model_config['model_id']}"
    brave_api_key = model_config.get("web_search", {}).get("apiKey")

    for step in range(max_steps):
        print(f"\n--- 第 {step + 1}/{max_steps} 轮思考 (Async) ---")

        response = await acompletion(
            model=litellm_model_name,
            api_base=model_config['base_url'],
            api_key=model_config['api_key'],
            max_tokens=model_config['max_tokens'],
            messages=messages,
            tools=tools_schema,
            tool_choice="auto"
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
                    results = [{"error": f"未知工具: {tool_call.function.name}"}]

                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "name": tool_call.function.name,
                    "content": json.dumps(results, ensure_ascii=False)
                })
            continue
        else:
            print("\n✅ AI 最终回复:", response_message.content)
            return


def load_model_config(config_path: str, provider_name: str, target_model_id: str):
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config_data = json.load(f)

        provider_config = config_data.get(provider_name)
        if not provider_config:
            raise ValueError(f"找不到 Provider: {provider_name}")

        for model in provider_config.get("models", []):
            if model.get("id") == target_model_id:
                return {
                    "base_url": provider_config.get("baseUrl"),
                    "api_type": provider_config.get("api"),
                    "model_id": model.get("id"),
                    "api_key": model.get("api-token"),
                    "max_tokens": model.get("maxTokens"),
                    "web_search": model.get("web", {}).get("search", {})
                }
        raise ValueError(f"在 {provider_name} 中找不到模型: {target_model_id}")

    except FileNotFoundError:
        print(f"❌ 找不到配置文件: {config_path}")
        return None
    except Exception as e:
        print(f"加载配置失败: {e}")
        return None


if __name__ == "__main__":
    my_config = load_model_config("config.json", "nvidia", "openai/gpt-oss-120b")

    if my_config:
        asyncio.run(run_async_agent(
            "帮我查一下今天 Python 最新版本，然后建个文件记录下来。",
            my_config,
            max_steps=20,
        ))
    else:
        print("无法加载模型配置，程序退出")