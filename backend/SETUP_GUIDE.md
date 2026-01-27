# CineMotion Pro - Complete Automation Setup Guide

Complete pipeline automation: Upload Photos → Generate Prompts → Create Videos → Download Results

## Architecture Overview

```
Frontend (React)     →     Backend (Node.js)     →     AI Video API
- Upload photos            - Secure API keys            - Runway Gen-3
- Select movements         - Handle requests            - Replicate
- Display progress         - Poll for completion        - Luma AI
- Download videos          - Serve video files
```

## Prerequisites

- Raspberry Pi 5 (or any computer with Node.js)
- Node.js 18+ and npm
- API key from at least one video generation service

---

## Part 1: Get API Keys

### Option A: Replicate (Recommended to Start)

**Easiest to set up, multiple models available**

1. Go to https://replicate.com
2. Sign up for an account
3. Go to https://replicate.com/account/api-tokens
4. Create a new API token
5. Copy the token (starts with `r8_...`)
6. Cost: ~$0.01-0.10 per video depending on model

**Available Models:**
- Stable Video Diffusion (best for general use)
- Zeroscope (fast generation)
- AnimateDiff (stylized animations)

### Option B: Runway Gen-3 (Best Quality)

**Industry-leading cinematic quality**

1. Go to https://runwayml.com
2. Sign up and verify your account
3. Add payment method (pay-as-you-go)
4. Go to Settings → API Keys
5. Create new API key
6. Cost: ~$0.25 per 5-second video

### Option C: Luma AI Dream Machine

**Good balance of speed and quality**

1. Go to https://lumalabs.ai
2. Sign up for Dream Machine
3. Navigate to API settings
4. Generate API key
5. Cost: Credits-based, check current pricing

---

## Part 2: Backend Server Setup

### Step 1: Create Backend Directory

```bash
# On your Raspberry Pi
cd ~
mkdir cinemation-backend
cd cinemation-backend
```

### Step 2: Copy Server Files

Copy these files to the `cinemation-backend` directory:
- `server.js` (main server code)
- `package-backend.json` (rename to `package.json`)
- `.env.example` (configuration template)

```bash
# If you downloaded them, copy like this:
cp ~/Downloads/server.js .
cp ~/Downloads/package-backend.json package.json
cp ~/Downloads/.env.example .env
```

### Step 3: Install Dependencies

```bash
npm install
```

This installs:
- `express` - Web server framework
- `multer` - File upload handling
- `cors` - Cross-origin request support
- `node-fetch` - HTTP requests to APIs
- `dotenv` - Environment variable management

### Step 4: Configure API Keys

```bash
nano .env
```

Add your API keys:

```env
PORT=3001

# Add the key for whichever service you're using
REPLICATE_API_KEY=r8_your_actual_key_here
RUNWAY_API_KEY=your_runway_key_here
LUMA_API_KEY=your_luma_key_here
```

Save (Ctrl+O, Enter, Ctrl+X)

### Step 5: Create Uploads Directory

```bash
mkdir uploads
```

### Step 6: Start the Backend Server

```bash
npm start
```

You should see:
```
🎬 CineMotion API Server running on port 3001
📡 Health check: http://localhost:3001/health
```

**Test it:**
```bash
curl http://localhost:3001/health
```

Should return: `{"status":"ok","message":"CineMotion API Server Running"}`

---

## Part 3: Frontend Setup (Update Existing App)

### Step 1: Update Your Frontend Code

Replace your current `src/App.jsx` with the automated version:

```bash
cd ~/cinemation-app
cp ~/Downloads/photo-to-video-app-automated.jsx src/App.jsx
```

### Step 2: Verify API URL

Make sure the frontend is pointing to your backend:

```bash
nano src/App.jsx
```

Find this line (around line 13):
```javascript
const API_BASE_URL = 'http://localhost:3001/api';
```

If accessing from another device, change to:
```javascript
const API_BASE_URL = 'http://YOUR_PI_IP_ADDRESS:3001/api';
```

### Step 3: Restart Frontend

```bash
npm run dev -- --host
```

---

## Part 4: Using the Automated Pipeline

### Complete Workflow:

1. **Start Backend Server**
   ```bash
   cd ~/cinemation-backend
   npm start
   ```

2. **Start Frontend** (in another terminal)
   ```bash
   cd ~/cinemation-app
   npm run dev -- --host
   ```

3. **Open Browser**
   - Go to `http://YOUR_PI_IP:5173`

4. **Upload Photos**
   - Click "Choose Photos" or drag and drop
   - Select multiple images

5. **Configure Movements**
   - Click on each photo
   - Select desired camera movement

6. **Select Provider**
   - Choose from dropdown: Replicate, Runway, or Luma
   - Make sure you have the corresponding API key configured

7. **Generate Prompts**
   - Click "Generate Prompts" button
   - Wait for prompts to appear (instant, done locally)

8. **Generate Videos**
   - Click "Generate Videos" button (generates ALL)
   - Or click individual "Generate Video" buttons
   - Backend uploads images and starts video generation

9. **Monitor Progress**
   - Status updates automatically every 5 seconds
   - Watch status badges change:
     - 🕐 Idle
     - ⏳ Generating (spinner)
     - ✅ Completed (green check)
     - ❌ Failed (red X)

10. **Download Videos**
    - Click individual "Download Video" buttons
    - Or click "Download All" to get everything at once
    - Videos save as `cinemation-video-[id].mp4`

---

## Part 5: Advanced Configuration

### Run Backend as Service (Auto-start on boot)

```bash
sudo nano /etc/systemd/system/cinemation-backend.service
```

Add:
```ini
[Unit]
Description=CineMotion Backend API Server
After=network.target

[Service]
Type=simple
User=joe
WorkingDirectory=/home/joe/cinemation-backend
ExecStart=/usr/bin/node server.js
Restart=on-failure
Environment=NODE_ENV=production

[Install]
WantedBy=multi-user.target
```

Enable:
```bash
sudo systemctl enable cinemation-backend
sudo systemctl start cinemation-backend
sudo systemctl status cinemation-backend
```

### Production Deployment

For production use, consider:

1. **Reverse Proxy (Nginx)**
   ```bash
   sudo apt install nginx
   ```

2. **SSL Certificate (Let's Encrypt)**
   ```bash
   sudo apt install certbot python3-certbot-nginx
   ```

3. **Process Manager (PM2)**
   ```bash
   npm install -g pm2
   pm2 start server.js --name cinemation-backend
   pm2 startup
   pm2 save
   ```

4. **Database for Job Storage**
   - Replace in-memory `Map()` with PostgreSQL or MongoDB
   - Persist job status across server restarts

---

## Troubleshooting

### Backend won't start

```bash
# Check if port 3001 is already in use
sudo lsof -i :3001

# Kill the process if needed
sudo kill -9 <PID>
```

### API calls fail

```bash
# Check server logs
cd ~/cinemation-backend
npm start

# Look for errors when generating videos
# Common issues:
# - Invalid API key
# - Insufficient credits
# - API rate limits
```

### Frontend can't connect to backend

1. Check backend is running: `curl http://localhost:3001/health`
2. Check firewall: `sudo ufw status`
3. Verify API_BASE_URL in frontend code
4. Check browser console (F12) for CORS errors

### Videos fail to generate

Check backend terminal for error messages:
- **401 Unauthorized**: Invalid API key
- **402 Payment Required**: Insufficient credits
- **429 Too Many Requests**: Rate limited, wait and retry
- **500 Server Error**: API service issue, check status page

---

## Cost Estimates

### Per Video (5 seconds):

**Replicate:**
- Stable Video Diffusion: ~$0.03-0.10
- Varies by model

**Runway Gen-3:**
- Gen-3 Alpha Turbo: ~$0.25
- Gen-3 Alpha: ~$0.50

**Luma Dream Machine:**
- Check current pricing (credits-based)

### Monthly Estimates:

- **10 videos/day** × 30 days = 300 videos
- Replicate: ~$9-30/month
- Runway: ~$75-150/month
- Luma: Check pricing tier

---

## API Documentation Links

- **Replicate**: https://replicate.com/docs
- **Runway**: https://docs.runwayml.com
- **Luma**: https://docs.lumalabs.ai

---

## Support

For issues:
1. Check server logs
2. Check browser console
3. Verify API keys are valid
4. Check API service status pages
5. Ensure sufficient account credits

---

## Next Steps

Once working:
- Experiment with different camera movements
- Try different AI models on Replicate
- Adjust motion parameters for different effects
- Set up automatic backups of generated videos
- Create custom prompts for specific styles

Happy automated video generation! 🎬
