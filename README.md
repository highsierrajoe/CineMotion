# CineMotion Pro

AI-powered video generation platform for real estate photography. Converts static images into cinematic video clips using Runway Gen-4 Turbo and Claude AI.

## Features
- 8 cinematic camera movements (dolly, crane, orbit, pan)
- AI-powered prompt generation with Claude Vision
- Editable prompts before generation
- Multiple resolution options (720p, 540p, 360p)
- 5 or 10 second video duration
- Built-in video player with controls
- Mobile-friendly downloads
- Real-time status polling

## Setup

### Backend
```bash
cd backend
npm install
# Create .env with RUNWAY_API_KEY and ANTHROPIC_API_KEY
npm start  # Runs on port 3001
```

### Frontend
```bash
cd frontend
npm install
npm run dev  # Runs on port 5173
```

## Tech Stack
- Backend: Node.js, Express, Sharp, Multer
- Frontend: React, Vite, Tailwind CSS
- APIs: Runway Gen-4 Turbo, Claude Sonnet 4

## API Keys Required
- Runway API: https://app.runwayml.com/settings/api
- Anthropic Claude: https://console.anthropic.com/settings/keys

## Development
Open in Cursor IDE for AI-assisted development.
