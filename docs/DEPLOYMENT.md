# Deploying: read this before using Vercel

**This version cannot be deployed to Vercel as it is.** It was designed to run on one
person's computer. Limits below were read from Vercel's documentation on
30 November 2026 and can change.

## What stops it

| CodeGraph AI | Vercel Functions |
|---|---|
| Python 3.10 with pinned packages | Python [3.12, 3.13 or 3.14](https://vercel.com/docs/functions/runtimes/python) |
| About 1 GB of installed Python packages | 500 MB per Python function; [up to 5 GB only in a beta](https://vercel.com/docs/functions/limitations) |
| Stores projects, graphs, ChromaDB and the cache on disk | [Read-only disk](https://vercel.com/docs/functions/runtimes); only `/tmp` (500 MB), lost when an instance stops |
| Uploads up to 100 MB | [Request bodies up to 4.5 MB](https://vercel.com/docs/functions/limitations) (20 MiB in a paid beta) |
| Answers may take up to 10 minutes on a CPU | 300 seconds maximum on the free Hobby plan |
| Calls Ollama on the same computer only | No local Ollama service in a function |

## Security

The application has **no user accounts or passwords**. It accepts requests only for
`localhost`. If it were published by simply loosening that rule, anyone with the
address could read, upload and delete projects. Do not expose it to the internet
before authentication and per-user separation have been added.

## Options

1. **Keep it local.** Nothing to change. Free, and your code stays on your computer.
2. **Frontend on Vercel, backend elsewhere.** The backend needs a server with a
   persistent disk and enough memory for the models. Code changes needed: a
   configurable backend address, allowed hosts and origins, authentication and HTTPS.
3. **Whole application on one server or container with a persistent disk.** The
   backend already serves the frontend, so this changes the least. It still needs
   authentication, HTTPS, the host and origin settings, and somewhere to run Ollama
   (the app currently allows only a local one).
4. **Rebuild for Vercel.** Move to a newer Python, hosted storage and a vector
   database, direct-to-storage uploads, hosted embedding and language models, and
   authentication. This is a large redesign, and code would leave your computer.

A demonstration with the sample project only, with uploads disabled and without the
models, would be a smaller version of option 4. It also needs code changes.
