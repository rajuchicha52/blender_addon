"""api_client.py
Handles all API calls with retry logic and clean fallback signalling.
Returns (success: bool, content: str | None, error: str | None).
No bpy imports — pure Python networking only.
"""

import json
import time
import re
import certifi
import requests


# ===================================================================
# API CLIENT ADAPTERS
# ===================================================================

class APIClient:
    def __init__(self, api_key, model, timeout):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def build_request(self, system_prompt, scene_data, image_b64):
        raise NotImplementedError

    def parse_response(self, response_text):
        raise NotImplementedError
        
    def do_request(self, system_prompt, scene_data, image_b64):
        """Make HTTP request with proper SSL certificate verification."""
        url, headers, payload = self.build_request(system_prompt, scene_data, image_b64)
        
        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=self.timeout,
            verify=certifi.where()
        )
        response.raise_for_status()
        return self.parse_response(response.text)


class OpenAIClient(APIClient):
    def build_request(self, system_prompt, scene_data, image_b64):
        url = 'https://api.openai.com/v1/chat/completions'
        
        prompt_text = (
            'Here is the Blender scene as JSON:\n\n'
            f'```json\n{json.dumps(scene_data, indent=2)}\n```\n\n'
            'Analyze this jewelry scene and provide Python scripts to fix any issues.'
        )
        if image_b64:
            prompt_text += (
                '\n\nA viewport screenshot was captured, but the current API request does not attach binary image data directly.'
            )

        payload = {
            'model': self.model,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': prompt_text},
            ],
            'max_tokens': 4000,
            'temperature': 0.3,
        }
        
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {self.api_key}',
        }
        
        return url, headers, payload
        
    def parse_response(self, response_text):
        result = json.loads(response_text)
        content = result['choices'][0]['message']['content']
        return _normalize_content(content)


class ClaudeClient(APIClient):
    def build_request(self, system_prompt, scene_data, image_b64):
        url = 'https://api.anthropic.com/v1/messages'

        prompt_text = (
            'Here is the Blender scene as JSON:\n\n'
            f'```json\n{json.dumps(scene_data, indent=2)}\n```\n\n'
            'Analyze this jewelry scene and provide Python scripts to fix any issues. '
            'Output MUST be valid JSON matching the system prompt schema.'
        )
        if image_b64:
            prompt_text += (
                '\n\nA viewport screenshot was captured, but the current API request does not attach binary image data directly.'
            )

        payload = {
            'model': self.model,
            'system': system_prompt,
            'messages': [
                {'role': 'user', 'content': prompt_text},
            ],
            'max_tokens': 4000,
            'temperature': 0.3,
        }
        
        headers = {
            'Content-Type': 'application/json',
            'x-api-key': self.api_key,
            'anthropic-version': '2023-06-01',
        }
        
        return url, headers, payload
        
    def parse_response(self, response_text):
        result = json.loads(response_text)
        content = result['content'][0]['text']
        return _normalize_content(content)


class GeminiClient(APIClient):
    def build_request(self, system_prompt, scene_data, image_b64):
        url = f'https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}'
        
        prompt_text = (
            system_prompt + '\n\n'
            'Here is the Blender scene as JSON:\n\n'
            f'```json\n{json.dumps(scene_data, indent=2)}\n```\n\n'
            'Analyze this jewelry scene and provide Python scripts to fix any issues. '
            'Output MUST be valid JSON matching the system prompt schema.'
        )
        if image_b64:
            prompt_text += (
                '\n\nA viewport screenshot was captured, but the current API request does not attach binary image data directly.'
            )

        payload = {
            'contents': [{'text': prompt_text}],
            'generationConfig': {
                'temperature': 0.3,
                'responseMimeType': 'application/json',
            }
        }
        
        headers = {'Content-Type': 'application/json'}
        
        return url, headers, payload
        
    def parse_response(self, response_text):
        result = json.loads(response_text)
        candidates = result.get('candidates', [])
        if not candidates:
            raise ValueError('No candidates in Gemini response')

        content = candidates[0].get('content')
        if isinstance(content, dict):
            if 'text' in content:
                return _strip_code_fence(content['text'])
            if 'parts' in content:
                for part in content['parts']:
                    if isinstance(part, dict) and 'text' in part:
                        return _strip_code_fence(part['text'])
        elif isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and 'text' in item:
                    return _strip_code_fence(item['text'])
                if isinstance(item, dict) and 'parts' in item:
                    for part in item['parts']:
                        if isinstance(part, dict) and 'text' in part:
                            return _strip_code_fence(part['text'])

        raise ValueError('Unexpected Gemini response format')


class NVIDIAClient(APIClient):
    def build_request(self, system_prompt, scene_data, image_b64):
        url = 'https://integrate.api.nvidia.com/v1/chat/completions'

        prompt_text = (
            'Here is the Blender scene as JSON:\n\n'
            f'```json\n{json.dumps(scene_data, indent=2)}\n```\n\n'
            'Analyze this jewelry scene and provide Python scripts to fix any issues. '
            'Output MUST be valid JSON matching the system prompt schema.'
        )

        user_content = prompt_text
        if image_b64:
            user_content = [
                {'type': 'text', 'text': prompt_text},
                {'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{image_b64}'}},
            ]

        payload = {
            'model': self.model,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_content},
            ],
            'max_tokens': 8192,
            'temperature': 0.3,
            'top_p': 0.95,
            'stream': False,
        }

        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'Authorization': f'Bearer {self.api_key}',
        }

        return url, headers, payload

    def parse_response(self, response_text):
        result = json.loads(response_text)
        content = result['choices'][0]['message']['content']
        return _normalize_content(content)


def _strip_code_fence(text):
    if not isinstance(text, str):
        return text
    text = text.strip()
    if text.startswith('```'):
        match = re.search(r'```(?:json)?\s*(.*?)\s*```$', text, re.DOTALL)
        if match:
            return match.group(1).strip()
    return text


def _normalize_content(content):
    if isinstance(content, dict):
        return json.dumps(content)
    if isinstance(content, list):
        return json.dumps(content)
    return _strip_code_fence(content)


def _http_error_details(error):
    """Return stable HTTP status/body details from a requests HTTPError."""
    response = getattr(error, 'response', None)
    if response is None:
        return None, str(error)
    return response.status_code, response.text


# ===================================================================
# PUBLIC API
# ===================================================================

def ask_ai(api_key, system_prompt, scene_data, image_b64=None,
           model='gpt-4o', provider='OPENAI', timeout=30, retries=1):
    """
    Send scene data to the selected AI provider.
    Returns (True, content, None) on success or (False, None, error_message).
    """
    if not api_key:
        return False, None, 'No API key configured'

    providers = {
        'OPENAI': OpenAIClient,
        'CLAUDE': ClaudeClient,
        'GEMINI': GeminiClient,
        'NVIDIA': NVIDIAClient,
    }
    
    client_cls = providers.get(provider, OpenAIClient)
    client = client_cls(api_key, model, timeout)

    last_error = ''
    for attempt in range(retries + 1):
        try:
            content = client.do_request(system_prompt, scene_data, image_b64)
            return True, content, None
        except requests.exceptions.HTTPError as e:
            status_code, body = _http_error_details(e)
            last_error = f'HTTP {status_code}: {body[:300]}'
            if isinstance(status_code, int) and 400 <= status_code < 500 and status_code != 429:
                break
            if attempt < retries:
                time.sleep(1 + attempt * 2)
        except requests.exceptions.ConnectionError as e:
            last_error = f'Connection error: {str(e)}'
            if attempt < retries:
                time.sleep(1 + attempt * 2)
        except requests.exceptions.Timeout as e:
            last_error = f'Timeout after {timeout}s (attempt {attempt + 1})'
            if attempt < retries:
                time.sleep(1 + attempt * 2)
        except requests.exceptions.RequestException as e:
            last_error = f'Request error: {str(e)}'
            if attempt < retries:
                time.sleep(1 + attempt * 2)
        except Exception as e:
            last_error = str(e)
            break

    return False, None, last_error


def ask_ai_text(api_key, system_prompt, user_prompt,
                model='gpt-4o', provider='OPENAI', timeout=30, retries=1,
                response_json=False):
    """
    Send a plain text prompt to the selected AI provider.
    Returns (True, content, None) or (False, None, error_message).
    """
    if not api_key:
        return False, None, 'No API key configured'

    last_error = ''
    for attempt in range(retries + 1):
        try:
            if provider == 'OPENAI':
                url = 'https://api.openai.com/v1/chat/completions'
                payload = {
                    'model': model,
                    'messages': [
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': user_prompt},
                    ],
                    'max_tokens': 4000,
                    'temperature': 0.2,
                }
                if response_json:
                    payload['response_format'] = {'type': 'json_object'}
                headers = {
                    'Content-Type': 'application/json',
                    'Authorization': f'Bearer {api_key}',
                }

                resp = requests.post(url, headers=headers, json=payload, timeout=timeout, verify=certifi.where())
                resp.raise_for_status()
                raw = resp.json()['choices'][0]['message']['content']

            elif provider == 'CLAUDE':
                url = 'https://api.anthropic.com/v1/messages'
                payload = {
                    'model': model,
                    'system': system_prompt,
                    'messages': [{'role': 'user', 'content': user_prompt}],
                    'max_tokens': 4000,
                    'temperature': 0.2,
                }
                headers = {
                    'Content-Type': 'application/json',
                    'x-api-key': api_key,
                    'anthropic-version': '2023-06-01',
                }

                resp = requests.post(url, headers=headers, json=payload, timeout=timeout, verify=certifi.where())
                resp.raise_for_status()
                raw = resp.json()['content'][0]['text']

            elif provider == 'GEMINI':
                url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}'
                prompt_text = system_prompt + '\n\n' + user_prompt
                payload = {
                    'contents': [{'parts': [{'text': prompt_text}]}],
                    'generationConfig': {
                        'temperature': 0.2,
                        'responseMimeType': 'application/json' if response_json else 'text/plain',
                    },
                }
                headers = {'Content-Type': 'application/json'}

                resp = requests.post(url, headers=headers, json=payload, timeout=timeout, verify=certifi.where())
                resp.raise_for_status()
                result = resp.json()
                candidates = result.get('candidates', [])
                if not candidates:
                    raise ValueError('No candidates in Gemini response')
                raw = ''
                content = candidates[0].get('content', {})
                for part in content.get('parts', []):
                    if isinstance(part, dict) and 'text' in part:
                        raw += part['text']

            elif provider == 'NVIDIA':
                url = 'https://integrate.api.nvidia.com/v1/chat/completions'
                payload = {
                    'model': model,
                    'messages': [
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': user_prompt},
                    ],
                    'max_tokens': 8192,
                    'temperature': 0.2,
                    'top_p': 0.95,
                    'stream': False,
                }
                headers = {
                    'Content-Type': 'application/json',
                    'Accept': 'application/json',
                    'Authorization': f'Bearer {api_key}',
                }

                resp = requests.post(url, headers=headers, json=payload, timeout=timeout, verify=certifi.where())
                resp.raise_for_status()
                raw = resp.json()['choices'][0]['message']['content']

            else:
                raise ValueError(f'Unsupported AI provider: {provider}')

            return True, _normalize_content(raw), None

        except requests.exceptions.HTTPError as e:
            status_code, body = _http_error_details(e)
            last_error = f'HTTP {status_code}: {body[:300]}'
            if isinstance(status_code, int) and 400 <= status_code < 500 and status_code != 429:
                break
            if attempt < retries:
                time.sleep(1 + attempt * 2)
        except requests.exceptions.Timeout:
            last_error = f'Timeout after {timeout}s (attempt {attempt + 1})'
            if attempt < retries:
                time.sleep(1 + attempt * 2)
        except requests.exceptions.RequestException as e:
            last_error = f'Request error: {str(e)}'
            if attempt < retries:
                time.sleep(1 + attempt * 2)
        except Exception as e:
            last_error = str(e)
            break

    return False, None, last_error


def call_ai_agent(api_key, prompt, context, mode,
                  model='gpt-4o', provider='OPENAI', timeout=30, retries=0):
    """
    Unified AI entry point for jewelry agent actions.

    mode: build | analyze | improve | fix_code | report
    context: dict or string with scene summary, previous scripts, errors, etc.
    """
    context_text = context if isinstance(context, str) else json.dumps(context, indent=2)
    system_prompt = """You are the single AI Jewelry Agent for a Blender add-on.

Return ONLY valid JSON. Choose a response shape based on mode:

For mode "build":
{
  "status": "ok",
  "message": "short summary",
  "script": "import bpy\\nimport math\\n# complete executable Blender Python that creates the requested jewelry",
  "change_summary": ""
}

For mode "analyze" or "report":
{
  "status": "ok",
  "message": "scene analysis or report",
  "issues": ["issue 1"],
  "script": "",
  "change_summary": ""
}

For mode "improve" or "fix_code":
{
  "status": "ok",
  "message": "short summary",
  "script": "import bpy\\n# executable Blender Python",
  "change_summary": "what changed and why"
}

For build, improve, and fix_code, return a complete standalone Blender Python script.
Do not return build plans, generator names, pseudocode, markdown, or code fences.
Do not import my_agent, tool_registry, generators, or any add-on helper module.
The script must create real Blender objects directly with bpy/bmesh/math/mathutils.
For a necklace, create the chain links, pendant, bail/connector, materials, transforms, and object names directly in the script.
Use millimeter values converted to Blender meters with scale = 0.001.
"""
    user_prompt = (
        f"Mode: {mode}\n\n"
        f"User prompt:\n{prompt}\n\n"
        f"Context:\n{context_text}\n"
    )
    ok, content, err = ask_ai_text(
        api_key,
        system_prompt,
        user_prompt,
        model=model,
        provider=provider,
        timeout=timeout,
        retries=retries,
        response_json=True,
    )
    if not ok:
        return False, None, err
    try:
        return True, json.loads(content), None
    except (TypeError, json.JSONDecodeError) as exc:
        return False, None, f'Invalid unified agent JSON: {exc}; raw={str(content)[:300]}'

