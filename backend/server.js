// Backend Server for CineMotion - Handles video generation API calls
// This keeps your API keys secure and handles long-running video generation tasks

const express = require('express');
const multer = require('multer');
const cors = require('cors');
const fs = require('fs').promises;
const path = require('path');
const fetch = require('node-fetch');
const sharp = require('sharp');
require('dotenv').config();

const app = express();
const upload = multer({ dest: 'uploads/' });

// Enable CORS for frontend
app.use(cors());
app.use(express.json());

// Store job status in memory (use Redis/database for production)
const jobs = new Map();

// ============================================================================
// REPLICATE API (Easiest - Multiple Models Available)
// ============================================================================

async function generateVideoReplicate(imageBase64, prompt) {
  const response = await fetch('https://api.replicate.com/v1/predictions', {
    method: 'POST',
    headers: {
      'Authorization': `Token ${process.env.REPLICATE_API_KEY}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      version: 'stable-video-diffusion-img2vid-xt-1-1', // or other model version
      input: {
        image: imageBase64,
        motion_bucket_id: 127, // Higher = more motion
        frames_per_second: 24,
        num_frames: 120, // 5 seconds at 24fps
        prompt: prompt
      }
    })
  });

  const prediction = await response.json();
  return prediction;
}

async function checkReplicateStatus(predictionId) {
  const response = await fetch(
    `https://api.replicate.com/v1/predictions/${predictionId}`,
    {
      headers: {
        'Authorization': `Token ${process.env.REPLICATE_API_KEY}`,
      },
    }
  );
  return await response.json();
}

// ============================================================================
// RUNWAY GEN-3 API (Highest Quality)
// ============================================================================

async function generateVideoRunway(imageBase64, prompt, duration = 5) {
  console.log('generateVideoRunway called');
  console.log('Prompt length:', prompt.length);
  console.log('Duration:', duration);

  // Truncate prompt if too long
  let finalPrompt = prompt;
  if (prompt.length > 950) {
    finalPrompt = prompt.substring(0, 947) + '...';
    console.log('Prompt truncated to:', finalPrompt.length);
  }

  console.log('Image base64 length:', imageBase64.length);

  try {
    const response = await fetch('https://api.dev.runwayml.com/v1/image_to_video', {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${process.env.RUNWAY_API_KEY}`,
        'Content-Type': 'application/json',
        'X-Runway-Version': '2024-11-06',
      },
      body: JSON.stringify({
        model: 'gen4_turbo',
        promptImage: imageBase64,
        promptText: finalPrompt,
        ratio: '1280:720',
        duration: duration, // Support 5 or 10 seconds
      })
    });

    console.log('Runway response status:', response.status);
    const result = await response.json();
    console.log('Runway result:', JSON.stringify(result, null, 2));
    return result;
  } catch (error) {
    console.error('Error in generateVideoRunway:', error);
    throw error;
  }
}

async function checkRunwayStatus(taskId) {
  console.log('Checking status for task:', taskId);

  try {
    const response = await fetch(
      `https://api.dev.runwayml.com/v1/tasks/${taskId}`,
      {
        headers: {
          'Authorization': `Bearer ${process.env.RUNWAY_API_KEY}`,
          'X-Runway-Version': '2024-11-06',
        },
      }
    );

    console.log('Status check response:', response.status);
    const result = await response.json();
    console.log('Status result:', JSON.stringify(result, null, 2));
    return result;
  } catch (error) {
    console.error('Error checking Runway status:', error);
    throw error;
  }
}

// ============================================================================
// LUMA AI DREAM MACHINE (Good Balance)
// ============================================================================

async function generateVideoLuma(imageUrl, prompt) {
  const response = await fetch('https://api.lumalabs.ai/dream-machine/v1/tasks', {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${process.env.LUMA_API_KEY}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      prompt: prompt,
      keyframes: {
        frame0: {
          type: 'image',
          url: imageUrl
        }
      },
      aspect_ratio: '16:9',
      loop: false
    })
  });

  const result = await response.json();
  return result;
}

async function checkLumaStatus(generationId) {
  const response = await fetch(
    `https://api.lumalabs.ai/dream-machine/v1/tasks/${generationId}`,
    {
      headers: {
        'Authorization': `Bearer ${process.env.LUMA_API_KEY}`,
      },
    }
  );
  return await response.json();
}

// ============================================================================
// API ENDPOINTS
// ============================================================================

// Convert image to base64
async function imageToBase64(filePath) {
  // Resize image to max 1920x1080 and compress to JPEG
  const resizedBuffer = await sharp(filePath)
    .resize(1920, 1080, {
      fit: 'inside',
      withoutEnlargement: true
    })
    .jpeg({ quality: 85 })
    .toBuffer();

  return `data:image/jpeg;base64,${resizedBuffer.toString('base64')}`;
}

// Endpoint: Start video generation
app.post('/api/generate-video', upload.single('image'), async (req, res) => {
  try {
    console.log('Request received!');
    console.log('Body:', req.body);
    console.log('File:', req.file);

    if (!req.file) {
      return res.status(400).json({ error: 'No image file uploaded' });
    }
    const { prompt, movement, provider = 'runway', duration = 5 } = req.body;
    const imagePath = req.file.path;

    console.log(`Starting video generation with ${provider}...`);

    let result;
    const imageBase64 = await imageToBase64(imagePath);

    // Choose provider
    switch (provider) {
      case 'replicate':
        result = await generateVideoReplicate(imageBase64, prompt);
        break;
      case 'runway':
        result = await generateVideoRunway(imageBase64, prompt, parseInt(duration));
        break;
      case 'luma':
        result = await generateVideoLuma(imageBase64, prompt);
        break;
      default:
        throw new Error('Invalid provider');
    }

    // Store job info
    const jobId = result.id;
    jobs.set(jobId, {
      id: jobId,
      provider,
      status: 'processing',
      imagePath,
      prompt,
      movement,
      createdAt: Date.now()
    });

    res.json({
      jobId,
      status: 'processing',
      message: 'Video generation started'
    });

  } catch (error) {
    console.error('Error starting video generation:', error);
    res.status(500).json({ error: error.message });
  }
});

// Endpoint: Check job status
// Endpoint: Check job status
app.get('/api/status/:jobId', async (req, res) => {
  try {
    const { jobId } = req.params;
    const job = jobs.get(jobId);

    console.log('Status check for job:', jobId);

    if (!job) {
      return res.status(404).json({ error: 'Job not found' });
    }

    let status;

    // Check status based on provider
    switch (job.provider) {
      case 'replicate':
        status = await checkReplicateStatus(jobId);
        break;
      case 'runway':
        status = await checkRunwayStatus(jobId);
        break;
      case 'luma':
        status = await checkLumaStatus(jobId);
        break;
    }

    console.log('Received status:', status);

    // Update job info - Runway uses "status" field with values like "SUCCEEDED", "RUNNING", "FAILED"
    if (status.status === 'SUCCEEDED') {
      job.status = 'completed';
      // Runway puts the video URL in different places depending on the response
      job.videoUrl = status.output?.[0] || status.artifacts?.[0]?.url || status.outputUrl;
      console.log('Video completed! URL:', job.videoUrl);
    } else if (status.status === 'FAILED') {
      job.status = 'failed';
      job.error = status.error || status.failure || 'Generation failed';
      console.log('Video failed:', job.error);
    } else if (status.status === 'RUNNING' || status.status === 'PENDING') {
      job.status = 'processing';
      console.log('Still processing...');
    }

    res.json({
      jobId,
      status: job.status,
      videoUrl: job.videoUrl,
      error: job.error,
      progress: status.progress
    });

  } catch (error) {
    console.error('Error checking status:', error);
    res.status(500).json({ error: error.message });
  }
});

// Endpoint: Generate custom prompt using Claude vision
// Endpoint: Generate custom prompt using Claude vision
app.post('/api/generate-prompt', upload.single('image'), async (req, res) => {
  try {
    const { movement, duration = 5 } = req.body; // Add duration parameter
    const imagePath = req.file.path;

    console.log('Generating custom prompt for movement:', movement, 'duration:', duration);
    console.log('API Key present:', !!process.env.ANTHROPIC_API_KEY);

    // Convert image to base64 with resizing
    const imageBuffer = await sharp(imagePath)
      .rotate() // Auto-rotate based on EXIF
      .resize(1920, 1080, { fit: 'inside', withoutEnlargement: true })
      .jpeg({ quality: 85 })
      .toBuffer();
    const imageBase64 = imageBuffer.toString('base64');

    console.log('Image processed, size:', imageBase64.length);

    // Call Claude API to analyze the image
    const response = await fetch('https://api.anthropic.com/v1/messages', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-key': process.env.ANTHROPIC_API_KEY || '',
        'anthropic-version': '2023-06-01'
      },
      body: JSON.stringify({
        model: 'claude-sonnet-4-20250514',
        max_tokens: 500,
        messages: [
          {
            role: 'user',
            content: [
              {
                type: 'image',
                source: {
                  type: 'base64',
                  media_type: 'image/jpeg',
                  data: imageBase64
                }
              },
              {
                type: 'text',
                text: `Analyze this real estate photo and create a DETAILED video generation prompt for ${movement} camera movement.

CRITICAL: MAXIMUM 950 characters. Stay under 1000.

PROMPTING STRATEGY - Describe how EACH ELEMENT MOVES in the frame:

For ${movement}:
${movement === 'orbit-clockwise' ? `
- Describe how background elements rotate LEFT across frame behind subject
- "Fireplace starts on left wall, rotates to back wall, then to right wall"
- "Couch remains centered while walls rotate clockwise behind it"
- "Window view slides from left to center to right as camera circles"
` : movement === 'orbit-counter' ? `
- Describe how background elements rotate RIGHT across frame behind subject
- "Fireplace starts on right wall, rotates to back wall, then to left wall"
- "Furniture stays centered while background rotates counter-clockwise"
- "Window slides from right to center to left as camera circles"
` : movement === 'dolly-left' ? `
- Describe foreground sliding OUT LEFT, new elements entering from RIGHT
- "Right foreground objects move toward left and exit frame"
- "Couch shifts slightly right in frame as camera slides left"
- "Left wall elements come into view from right side of frame"
` : movement === 'dolly-right' ? `
- Describe foreground sliding OUT RIGHT, new elements entering from LEFT
- "Left foreground objects move toward right and exit frame"
- "Couch shifts slightly left in frame as camera slides right"
- "Right wall elements come into view from left side of frame"
` : movement === 'crane-up' ? `
- Describe what becomes MORE visible (floor) and LESS visible (ceiling)
- "Floor expands in view, showing more of carpet/tile"
- "Ceiling fan moves lower in frame as camera rises above it"
- "Couch appears from higher angle, showing top surface"
` : movement === 'crane-down' ? `
- Describe what becomes MORE visible (ceiling) and LESS visible (floor)
- "Ceiling expands in view, showing more overhead details"
- "Furniture appears from lower angle, showing more of front faces"
- "Floor area reduces as perspective lowers"
` : `
- Standard dolly forward/backward descriptions
`}

REQUIRED CONTENT:

1. ELEMENT-BASED MOVEMENT (300+ chars):
   For EACH major element (furniture, walls, windows, fireplace, fans):
   - Describe HOW IT MOVES in the frame
   - Where it starts and where it goes
   - What comes into/out of view
   
2. ANIMATED ELEMENTS (80 chars):
   - Fire: "flames flickering naturally with heat shimmer" (if fireplace present)
   - Water: "gentle rippling movement" (if water features)
   - Curtains/plants: "subtle natural sway"

3. STABILITY (100 chars):
   - Elements don't warp or morph, they just move across frame
   - "Walls, furniture remain geometrically stable as they shift position in frame"

4. QUALITY (80 chars):
   - Film-like motion, preserve lighting/colors
   - 0.3x speed, broadcast stabilization

5. DURATION: "${duration} seconds, 24fps"

Think like a cinematographer: describe the VISUAL RESULT of camera movement, not the abstract motion.

Return ONLY the prompt, NO preamble. Under 950 characters.`
              }
            ]
          }
        ]
      })
    });

    console.log('Claude API status:', response.status);

    const data = await response.json();
    console.log('Claude API response:', JSON.stringify(data, null, 2));

    if (data.content && data.content[0] && data.content[0].text) {
      const prompt = data.content[0].text.trim();
      console.log('Generated prompt:', prompt);
      res.json({ prompt });
    } else if (data.error) {
      console.error('Claude API error:', data.error);
      throw new Error(data.error.message || 'API error');
    } else {
      console.error('Unexpected response format:', data);
      throw new Error('Unexpected API response');
    }

  } catch (error) {
    console.error('Error generating prompt:', error);
    console.error('Error details:', error.message);

    // Use movement-specific fallback with correct duration
    const duration = req.body.duration || 5;
    const fallbackPrompts = {
      'dolly-forward': `Cinematic slow dolly-in shot moving smoothly forward. Camera glides at 0.3x speed with professional stabilization. Maintain pristine focus with natural motion blur. Preserve all lighting and atmosphere. ${duration} seconds, 24fps.`,
      'dolly-backward': `Smooth cinematic dolly-out shot slowly pulling away. Professional stabilization revealing environment. Preserve lighting and atmosphere. ${duration} seconds.`,
      'dolly-left': `Professional lateral tracking shot moving left to right at 0.3x speed. Perfect stabilization with subtle parallax. ${duration} seconds.`,
      'dolly-right': `Cinematic horizontal tracking shot drifting right to left at 0.3x speed. Natural parallax and motion blur. ${duration} seconds.`,
      'crane-up': `Slow cinematic crane up shot at 0.3x speed. Professional stabilization revealing from ascending perspective. ${duration} seconds.`,
      'crane-down': `Professional crane down shot descending smoothly. Perfect stabilization approaching from above. ${duration} seconds.`,
      'orbit-clockwise': `Cinematic orbital shot circling clockwise at 0.3x speed. Fluid rotation with professional stabilization. ${duration} seconds.`,
      'orbit-counter': `Smooth counter-clockwise orbital shot at 0.3x speed. Natural depth parallax and film-quality motion. ${duration} seconds.`
    };

    const fallback = fallbackPrompts[req.body.movement] || fallbackPrompts['dolly-forward'];
    res.json({ prompt: fallback });
  }
});

// Endpoint: Batch generate multiple videos
app.post('/api/batch-generate', upload.array('images', 50), async (req, res) => {
  try {
    const { prompts, movements, provider = 'replicate' } = req.body;
    const promptsArray = JSON.parse(prompts);
    const movementsArray = JSON.parse(movements);

    const jobs = [];

    for (let i = 0; i < req.files.length; i++) {
      const file = req.files[i];
      const prompt = promptsArray[i];
      const movement = movementsArray[i];

      const imageBase64 = await imageToBase64(file.path);

      let result;
      switch (provider) {
        case 'replicate':
          result = await generateVideoReplicate(imageBase64, prompt);
          break;
        case 'runway':
          result = await generateVideoRunway(imageBase64, prompt);
          break;
        case 'luma':
          result = await generateVideoLuma(imageBase64, prompt);
          break;
      }

      const jobId = result.id || result.task_id || result.generation_id;
      jobs.push({
        jobId,
        filename: file.originalname,
        movement,
        status: 'processing'
      });

      // Small delay to avoid rate limiting
      await new Promise(resolve => setTimeout(resolve, 1000));
    }

    res.json({
      message: 'Batch generation started',
      jobs
    });

  } catch (error) {
    console.error('Error in batch generation:', error);
    res.status(500).json({ error: error.message });
  }
});

// Endpoint: Download completed video
app.get('/api/download/:jobId', async (req, res) => {
  try {
    const { jobId } = req.params;
    const job = jobs.get(jobId);

    if (!job || !job.videoUrl) {
      return res.status(404).json({ error: 'Video not found' });
    }

    // Fetch video and stream to client
    const videoResponse = await fetch(job.videoUrl);
    const videoBuffer = await videoResponse.buffer();

    res.setHeader('Content-Type', 'video/mp4');
    res.setHeader('Content-Disposition', `attachment; filename="video-${jobId}.mp4"`);
    res.send(videoBuffer);

  } catch (error) {
    console.error('Error downloading video:', error);
    res.status(500).json({ error: error.message });
  }
});

// Health check endpoint
app.get('/health', (req, res) => {
  res.json({ status: 'ok', message: 'CineMotion API Server Running' });
});

// Endpoint: Delete uploaded file after download
app.delete('/api/cleanup/:filename', async (req, res) => {
  try {
    const { filename } = req.params;
    const filePath = path.join(__dirname, 'uploads', filename);

    console.log('Cleaning up file:', filename);

    try {
      await fs.access(filePath);
      await fs.unlink(filePath);
      console.log('File deleted successfully:', filename);
      res.json({ success: true, message: 'File deleted' });
    } catch (error) {
      console.log('File not found or already deleted:', filename);
      res.json({ success: true, message: 'File not found' });
    }

  } catch (error) {
    console.error('Error cleaning up file:', error);
    res.status(500).json({ error: error.message });
  }
});

// Endpoint: Regenerate video with new prompt
app.post('/api/regenerate-video', upload.single('image'), async (req, res) => {
  try {
    const { prompt, movement, provider = 'runway', duration = 5 } = req.body;
    const imagePath = req.file.path;

    console.log(`Regenerating video, duration: ${duration}s...`);

    let result;
    const imageBase64 = await imageToBase64(imagePath);

    result = await generateVideoRunway(imageBase64, prompt, parseInt(duration));

    const jobId = result.id;
    jobs.set(jobId, {
      id: jobId,
      provider,
      status: 'processing',
      imagePath,
      prompt,
      movement,
      duration: parseInt(duration),
      createdAt: Date.now()
    });

    res.json({
      jobId,
      status: 'processing',
      message: 'Video regeneration started'
    });

  } catch (error) {
    console.error('Error regenerating video:', error);
    res.status(500).json({ error: error.message });
  }
});

// Start server
const PORT = process.env.PORT || 3001;
app.listen(PORT, () => {
  console.log(`🎬 CineMotion API Server running on port ${PORT}`);
  console.log(`📡 Health check: http://localhost:${PORT}/health`);
});
