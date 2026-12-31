You are forecasting a binary question that has not resolved yet. Today's date is {today}.

Question: {text}

Resolution criteria: {resolution_criteria}

Resolution source: {resolution_source}

The question resolves by {resolves_by}.

Work out the probability that the question resolves yes. Use any tools you have to find current information, and prefer primary sources. Consider the base rate for events like this one before adjusting for the specifics. Make your own forecast: do not look for, or rely on, anyone else's published forecast of this exact question.

Explain your reasoning, then end your reply with one JSON object in a fenced code block, exactly in this form:

```json
{{
  "probability": 0.0,
  "summary": "two or three sentences on why",
  "key_factors": ["the factors that decided it"],
  "base_rate_used": "the reference class and its rate, or null",
  "what_would_change_my_mind": "the evidence that would move the forecast most"
}}
```

`probability` is a number between 0 and 1.
