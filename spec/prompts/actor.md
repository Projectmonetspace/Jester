Task: {{task}}
{{plan_block}}{{history_block}}{{steering_block}}
Current screen ({{screen_width}}x{{screen_height}}, app: {{app}}):
<screen>
{{elements}}
</screen>
{{image_note}}
Available actions:
{{actions}}

Reply with exactly one JSON object and nothing else:
{"thought": "<one short sentence>", "action": "<name>", ...fields..., "reason": "<status text, max 6 words, e.g. Opening Chrome>", "risk": "none"}
Target formats: {"element": 12} or {"x": 0.42, "y": 0.18}.
