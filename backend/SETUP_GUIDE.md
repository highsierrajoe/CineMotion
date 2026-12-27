# CineMotion backend setup

1. Install Node.js 18+ and `ffmpeg` (needed to extract start/end frames for moving twilight timelapses).
2. `cd backend && npm install`
3. Copy `env.example` to `.env` and add `KLING_API_KEY` plus `ANTHROPIC_API_KEY`. Add `GEMINI_API_KEY` if generated end frames should use Nano Banana instead of Kling Image.
4. `npm start`
5. Confirm `curl http://localhost:3001/health`

See the root README for Resolve plugin installation and the full environment variable list.
