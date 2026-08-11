# Chapter 1 Course Articles

This directory contains the written lessons for the model-foundation chapter. It
does not define a shared runtime or inherit the startup assumptions of
`ch01/realtime-voice-agent`.

## Content Boundaries

- Keep model taxonomy and the general selection method independent of the
  customer-service case. Apply the same method to the course's shipping-support
  case only after the generic decision process is complete.
- The model-selection lesson covers the text-model stage after ASR transcription
  and before TTS synthesis. It may define structured decisions for evaluation,
  but leaves Prompt engineering, Workflow execution, Function Calling, RAG, and
  voice-chain implementation to their dedicated lessons.
- Use exact model versions, dated pricing, and measured results when a real
  comparison is performed. Teaching fixtures must be identified where they
  first appear and must not be presented as vendor benchmark results.
- Keep the main article understandable without a companion demo. Environment
  setup, credentials, and paid API execution belong in project documentation,
  not in the lesson body.

## Validation

- Follow the repository's `技术课程文章规范.md` for article structure, length,
  citations, summary, and exercises.
- Verify external claims against official documentation or primary papers and
  place links near the relevant claim.
- Store course diagrams as local exports under `img/<lesson-topic>/`, place each
  diagram beside the concept it explains, and follow it with a one-sentence
  reading conclusion. Keep an editable source link when the diagram was
  generated with an online diagram tool.
