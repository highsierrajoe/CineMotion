import React, { useState, useRef } from 'react';
import { Camera, Upload, Trash2, Download, Film, Loader, CheckCircle, XCircle, Clock, RefreshCw, Edit3, Sparkles, Play, Pause, RotateCcw, Crop, Monitor } from 'lucide-react';

const PhotoToVideoApp = () => {
  const [photos, setPhotos] = useState([]);
  const [generatedPrompts, setGeneratedPrompts] = useState({});
  const [editingPrompts, setEditingPrompts] = useState({});
  const [videoJobs, setVideoJobs] = useState({});
  const [generatingPrompts, setGeneratingPrompts] = useState({});
  const [showVideoPlayer, setShowVideoPlayer] = useState({});
  const [croppingPhoto, setCroppingPhoto] = useState(null);
  const [cropPosition, setCropPosition] = useState({ x: 0, y: 0 });
  const fileInputRef = useRef(null);

  const API_BASE_URL = 'http://localhost:3001/api';

  const cameraMovements = [
    { id: 'dolly-forward', name: 'Dolly Forward', description: 'Push in towards subject' },
    { id: 'dolly-backward', name: 'Dolly Backward', description: 'Pull away revealing space' },
    { id: 'dolly-left', name: 'Dolly Left', description: 'Move left' },
    { id: 'dolly-right', name: 'Dolly Right', description: 'Move right' },
    { id: 'crane-up', name: 'Crane Up', description: 'Elevate upward' },
    { id: 'crane-down', name: 'Crane Down', description: 'Lower downward' },
    { id: 'orbit-clockwise', name: 'Orbit CW', description: 'Circle clockwise' },
    { id: 'orbit-counter', name: 'Orbit CCW', description: 'Circle counter-CW' },
  ];

  const handleFileUpload = (event) => {
    const files = Array.from(event.target.files);
    const newPhotos = files.map((file, index) => ({
      id: Date.now() + index,
      file,
      preview: URL.createObjectURL(file),
      movement: 'dolly-forward',
      duration: 5,
      resolution: '720p',
      status: 'idle',
      cropX: 0,
      cropY: 0,
    }));
    setPhotos([...photos, ...newPhotos]);
  };

  const updatePhotoMovement = (photoId, movement) => {
    setPhotos(prevPhotos => prevPhotos.map(photo =>
      photo.id === photoId ? { ...photo, movement } : photo
    ));
  };

  const updatePhotoDuration = (photoId, duration) => {
    setPhotos(prevPhotos => prevPhotos.map(photo =>
      photo.id === photoId ? { ...photo, duration } : photo
    ));
  };

  const updatePhotoResolution = (photoId, resolution) => {
    setPhotos(prevPhotos => prevPhotos.map(photo =>
      photo.id === photoId ? { ...photo, resolution } : photo
    ));
  };

  const removePhoto = (photoId) => {
    const photo = photos.find(p => p.id === photoId);
    if (photo) {
      URL.revokeObjectURL(photo.preview);
    }
    setPhotos(prevPhotos => prevPhotos.filter(photo => photo.id !== photoId));
    delete generatedPrompts[photoId];
    delete videoJobs[photoId];
  };

  // Generate prompt for single photo
  const generatePromptForPhoto = async (photo) => {
    setGeneratingPrompts(prev => ({ ...prev, [photo.id]: true }));

    try {
      const formData = new FormData();
      formData.append('image', photo.file);
      formData.append('movement', photo.movement);
      formData.append('duration', photo.duration.toString()); // Add this line

      const response = await fetch(`${API_BASE_URL}/generate-prompt`, {
        method: 'POST',
        body: formData,
      });

      const result = await response.json();

      if (result.prompt) {
        setGeneratedPrompts(prev => ({ ...prev, [photo.id]: result.prompt }));
        setEditingPrompts(prev => ({ ...prev, [photo.id]: result.prompt }));
      }
    } catch (error) {
      console.error('Error generating prompt:', error);
      const defaultPrompt = getDefaultPrompt(photo.movement, photo.duration); // Pass duration here
      setGeneratedPrompts(prev => ({ ...prev, [photo.id]: defaultPrompt }));
      setEditingPrompts(prev => ({ ...prev, [photo.id]: defaultPrompt }));
    } finally {
      setGeneratingPrompts(prev => ({ ...prev, [photo.id]: false }));
    }
  };

  // Generate prompts for all photos
  const generateAllPrompts = async () => {
    for (const photo of photos) {
      if (!generatedPrompts[photo.id]) {
        await generatePromptForPhoto(photo);
        await new Promise(resolve => setTimeout(resolve, 1000));
      }
    }
  };

  const getDefaultPrompt = (movement, duration = 5) => {
    const prompts = {
      'dolly-forward': `Cinematic slow dolly-in shot moving smoothly forward toward the subject at 0.3x speed. Professional cinema camera on precision dolly tracks creating subtle depth compression as foreground and background elements shift their spatial relationships. Maintain razor-sharp focus on the subject throughout with natural film-like motion blur only on moving elements. If fireplace is present, animate flickering flames with realistic fire motion and subtle heat shimmer. Any visible water features should show gentle rippling movement. Window curtains can have slight natural sway from air circulation. Preserve all original lighting characteristics, color temperature, and atmospheric conditions exactly as captured. Temporal consistency is absolutely critical - ensure zero flickering, warping, morphing, or artifacts on static elements like walls, furniture, floors, or architectural details. Movement should feel like high-end cinema camera work from a professional real estate videographer. Smooth acceleration and deceleration. ${duration} seconds, 24fps cinematic look with professional grade stabilization.`,

      'dolly-backward': `Smooth cinematic dolly-out shot slowly pulling away from the subject at controlled 0.3x speed. Professional cinema camera retreating on precision tracks with broadcast-quality stabilization, gradually revealing more of the surrounding environment and spatial context while maintaining perfect focus on the main subject throughout the movement. Natural depth of field shifts as spatial relationships expand and change. Fireplace flames should flicker naturally with realistic fire motion if present. Any water features display gentle rippling. Window curtains may show subtle natural movement. Preserve original lighting quality, shadows, highlights, color grading, and atmospheric conditions with film-like motion characteristics. No jitter, no morphing, no temporal artifacts - only smooth, professional camera movement that feels authentic to real cinema production work. All static elements like walls, furniture, floors, ceilings, and architectural details must remain perfectly stable with zero warping or distortion. ${duration} seconds of pristine temporal consistency with cinematic motion blur.`,

      'dolly-left': `Camera slides left at 0.3x speed. Foreground objects on right side of frame move toward left edge and exit view. New foreground elements from the left side enter frame from right edge. The subject (furniture, room center) shifts slightly rightward in frame as camera moves left past it. Background walls show increased parallax - right wall becomes more visible while left wall area reduces. Fireplace moves rightward in frame if present, flames flickering naturally. Windows shift position right in frame. All elements remain geometrically stable and don't warp - they simply change position in frame due to camera's lateral slide. Film-like motion blur on foreground crossing frame. Professional stabilization keeps horizon level. Preserve lighting, shadows, colors. ${duration} seconds, 24fps, smooth left lateral slide with natural parallax depth.`,

      'dolly-right': `Camera slides right at 0.3x speed. Foreground objects on left side of frame move toward right edge and exit view. New foreground elements from the right side enter frame from left edge. The subject (furniture, room center) shifts slightly leftward in frame as camera moves right past it. Background walls show increased parallax - left wall becomes more visible while right wall area reduces. Fireplace moves leftward in frame if present, flames flickering naturally. Windows shift position left in frame. All elements remain geometrically stable and don't warp - they simply change position in frame due to camera's lateral slide. Film-like motion blur on foreground crossing frame. Professional stabilization keeps horizon level. Preserve lighting, shadows, colors. ${duration} seconds, 24fps, smooth right lateral slide with natural parallax depth.`,

      'crane-up': `Camera rises vertically upward at 0.3x speed. Floor becomes increasingly visible - more carpet, tile, or flooring detail appears. Ceiling area reduces and moves higher out of top of frame. Ceiling fans if present move lower in frame as camera rises above them. Furniture appears from progressively higher viewing angle - couch tops, table surfaces become more visible. Fireplace if present moves lower in frame, flames flickering at bottom third. Windows shift downward in frame. Room corners and upper wall areas move toward bottom of frame. Perspective changes from eye-level to elevated bird's eye view. All architectural elements like walls, floors, furniture remain geometrically perfect - only viewing angle changes as camera gains elevation. Background shows vertical parallax. Professional jib stabilization. Preserve lighting, colors, atmosphere. ${duration} seconds, 24fps, smooth vertical ascent with changing perspective.`,

      'crane-down': `Camera descends vertically downward at 0.3x speed. Ceiling becomes increasingly visible - more overhead details, ceiling texture appears. Floor area reduces and moves lower out of bottom of frame. Ceiling fans if present move higher in frame as camera lowers beneath them. Furniture appears from progressively lower viewing angle - front faces of couches, chair legs become more prominent. Fireplace if present moves higher in frame, flames visible higher up. Windows shift upward in frame. Room corners and lower wall areas move toward top of frame. Perspective changes from elevated view to ground-level view. All architectural elements like walls, ceilings, furniture remain geometrically perfect - only viewing angle changes as camera loses elevation. Background shows vertical parallax. Professional crane stabilization. Preserve lighting, shadows, colors. ${duration} seconds, 24fps, smooth vertical descent with changing perspective.`,

      'orbit-clockwise': `Camera circles clockwise around subject at 0.3x speed, maintaining fixed distance. Background rotates counter-clockwise behind subject as camera orbits. If fireplace starts on left wall, it rotates through back wall position, then appears on right wall as camera continues around. Right wall elements slide toward center, become back wall, then move to left side of frame. Couch or central furniture stays roughly centered while entire background rotates behind it - walls, windows, architectural details shift their frame position as camera circles. Ceiling fans remain visible as camera circles around them. Window views shift from left side to center to right side of frame during orbit. Each wall surface takes its turn being the background as camera completes circular path. Foreground elements on right exit left, foreground on left enters from right. All elements geometrically stable - walls don't warp, they rotate around subject. Depth parallax clearly shows circular motion. ${duration} seconds, 24fps, smooth clockwise orbital rotation revealing all sides.`,

      'orbit-counter': `Camera circles counter-clockwise around subject at 0.3x speed, maintaining fixed distance. Background rotates clockwise behind subject as camera orbits. If fireplace starts on right wall, it rotates through back wall position, then appears on left wall as camera continues around. Left wall elements slide toward center, become back wall, then move to right side of frame. Couch or central furniture stays roughly centered while entire background rotates behind it - walls, windows, architectural details shift their frame position as camera circles. Ceiling fans remain visible as camera circles. Window views shift from right side to center to left side of frame during orbit. Each wall surface takes its turn being the background as camera completes circular path. Foreground elements on left exit right, foreground on right enters from left. All elements geometrically stable - walls don't warp, they rotate around subject. Depth parallax clearly shows circular motion. ${duration} seconds, 24fps, smooth counter-clockwise orbital rotation.`,
    };

    return prompts[movement] || prompts['dolly-forward'];
  };

  const updatePrompt = (photoId, newPrompt) => {
    setEditingPrompts(prev => ({ ...prev, [photoId]: newPrompt }));
    setGeneratedPrompts(prev => ({ ...prev, [photoId]: newPrompt }));
  };

  const regeneratePrompt = (photoId) => {
    const photo = photos.find(p => p.id === photoId);
    if (photo) {
      generatePromptForPhoto(photo);
    }
  };

  // Generate video
  const generateVideoForPhoto = async (photo) => {
    try {
      const prompt = generatedPrompts[photo.id];
      if (!prompt) {
        alert('Please generate a prompt first!');
        return;
      }

      setPhotos(prevPhotos => prevPhotos.map(p =>
        p.id === photo.id ? { ...p, status: 'generating' } : p
      ));

      const formData = new FormData();
      formData.append('image', photo.file);
      formData.append('prompt', prompt);
      formData.append('movement', photo.movement);
      formData.append('provider', 'runway');
      formData.append('duration', photo.duration.toString());
      formData.append('resolution', photo.resolution || '720p');

      const response = await fetch(`${API_BASE_URL}/generate-video`, {
        method: 'POST',
        body: formData,
      });

      const result = await response.json();

      if (result.jobId) {
        setVideoJobs(prev => ({
          ...prev,
          [photo.id]: {
            jobId: result.jobId,
            status: 'processing',
            photoId: photo.id
          }
        }));

        pollJobStatus(photo.id, result.jobId);
      }

    } catch (error) {
      console.error('Error generating video:', error);
      setPhotos(prevPhotos => prevPhotos.map(p =>
        p.id === photo.id ? { ...p, status: 'failed' } : p
      ));
    }
  };

  // Regenerate video with potentially modified prompt
  const regenerateVideo = async (photo) => {
    try {
      const prompt = generatedPrompts[photo.id];
      if (!prompt) {
        alert('Please generate a prompt first!');
        return;
      }

      // Clean up old video file if exists
      if (videoJobs[photo.id]?.filename) {
        cleanupFile(videoJobs[photo.id].filename);
      }

      setPhotos(prevPhotos => prevPhotos.map(p =>
        p.id === photo.id ? { ...p, status: 'generating' } : p
      ));

      const formData = new FormData();
      formData.append('image', photo.file);
      formData.append('prompt', prompt);
      formData.append('movement', photo.movement);
      formData.append('provider', 'runway');
      formData.append('duration', photo.duration.toString());
      formData.append('resolution', photo.resolution || '720p');

      const response = await fetch(`${API_BASE_URL}/regenerate-video`, {
        method: 'POST',
        body: formData,
      });

      const result = await response.json();

      if (result.jobId) {
        setVideoJobs(prev => ({
          ...prev,
          [photo.id]: {
            jobId: result.jobId,
            status: 'processing',
            photoId: photo.id
          }
        }));

        pollJobStatus(photo.id, result.jobId);
      }

    } catch (error) {
      console.error('Error regenerating video:', error);
      setPhotos(prevPhotos => prevPhotos.map(p =>
        p.id === photo.id ? { ...p, status: 'failed' } : p
      ));
    }
  };

  const pollJobStatus = async (photoId, jobId) => {
    const checkStatus = async () => {
      try {
        const response = await fetch(`${API_BASE_URL}/status/${jobId}`);
        const result = await response.json();

        setVideoJobs(prev => ({
          ...prev,
          [photoId]: {
            ...prev[photoId],
            status: result.status,
            videoUrl: result.videoUrl,
            error: result.error
          }
        }));

        if (result.status === 'completed') {
          setPhotos(prevPhotos => prevPhotos.map(p =>
            p.id === photoId ? { ...p, status: 'completed' } : p
          ));
          setShowVideoPlayer(prev => ({ ...prev, [photoId]: true }));
          return true;
        } else if (result.status === 'failed') {
          setPhotos(prevPhotos => prevPhotos.map(p =>
            p.id === photoId ? { ...p, status: 'failed' } : p
          ));
          return true;
        }

        return false;
      } catch (error) {
        console.error('Error checking status:', error);
        return false;
      }
    };

    const interval = setInterval(async () => {
      const shouldStop = await checkStatus();
      if (shouldStop) {
        clearInterval(interval);
      }
    }, 5000);

    checkStatus();
  };

  const generateAllVideos = async () => {
    for (const photo of photos) {
      if (generatedPrompts[photo.id] && photo.status !== 'completed' && photo.status !== 'generating') {
        await generateVideoForPhoto(photo);
        await new Promise(resolve => setTimeout(resolve, 2000));
      }
    }
  };

  // Clean up file after download
  const cleanupFile = async (filename) => {
    try {
      await fetch(`${API_BASE_URL}/cleanup/${filename}`, {
        method: 'DELETE',
      });
    } catch (error) {
      console.error('Error cleaning up file:', error);
    }
  };

  // Download video
  const downloadVideo = async (photoId) => {
    const job = videoJobs[photoId];
    if (!job || !job.videoUrl) return;

    try {
      // Check if we're on iOS
      const isIOS = /iPhone|iPad|iPod/i.test(navigator.userAgent);
      const isSafari = /^((?!chrome|android).)*safari/i.test(navigator.userAgent);

      if (isIOS || isSafari) {
        // For iOS/Safari: Show instructions modal
        const shouldOpen = window.confirm(
          'On iPhone/iPad:\n\n' +
          '1. Tap "OK" to open the video\n' +
          '2. Press and hold on the video\n' +
          '3. Tap "Save Video" or "Add to Photos"\n\n' +
          'Or tap "Cancel" to copy the video link.'
        );

        if (shouldOpen) {
          // Open in new tab
          window.open(job.videoUrl, '_blank');
        } else {
          // Copy link to clipboard
          if (navigator.clipboard) {
            await navigator.clipboard.writeText(job.videoUrl);
            alert('Video link copied! Open in Safari and long-press to save.');
          } else {
            // Fallback: show link
            prompt('Copy this video link:', job.videoUrl);
          }
        }
      } else {
        // Desktop: Direct download
        const response = await fetch(job.videoUrl);
        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `cinemation-video-${photoId}.mp4`;
        document.body.appendChild(a);
        a.click();
        window.URL.revokeObjectURL(url);
        document.body.removeChild(a);
      }

      // Clean up uploaded file
      const photo = photos.find(p => p.id === photoId);
      if (photo && photo.file) {
        const filename = photo.file.name;
        cleanupFile(filename);
      }
    } catch (error) {
      console.error('Error downloading video:', error);
      alert('Download failed. Try copying the link instead.');
    }
  };

  const downloadAllVideos = async () => {
    for (const photo of photos) {
      if (photo.status === 'completed' && videoJobs[photo.id]?.videoUrl) {
        await downloadVideo(photo.id);
        await new Promise(resolve => setTimeout(resolve, 1000));
      }
    }
  };

  const getStatusIcon = (status) => {
    switch (status) {
      case 'completed':
        return <CheckCircle className="w-5 h-5 text-green-400" />;
      case 'failed':
        return <XCircle className="w-5 h-5 text-red-400" />;
      case 'generating':
        return <Loader className="w-5 h-5 text-blue-400 animate-spin" />;
      default:
        return <Clock className="w-5 h-5 text-gray-400" />;
    }
  };

  const VideoPlayer = ({ videoUrl, photoId }) => {
    const videoRef = useRef(null);
    const [playing, setPlaying] = useState(false);
    const [currentTime, setCurrentTime] = useState(0);
    const [duration, setDuration] = useState(0);

    const togglePlay = () => {
      if (playing) {
        videoRef.current?.pause();
      } else {
        videoRef.current?.play();
      }
      setPlaying(!playing);
    };

    const handleTimeUpdate = () => {
      if (videoRef.current) {
        setCurrentTime(videoRef.current.currentTime);
      }
    };

    const handleLoadedMetadata = () => {
      if (videoRef.current) {
        setDuration(videoRef.current.duration);
      }
    };

    const handleSeek = (e) => {
      const newTime = parseFloat(e.target.value);
      if (videoRef.current) {
        videoRef.current.currentTime = newTime;
        setCurrentTime(newTime);
      }
    };

    return (
      <div className="relative aspect-video bg-black rounded-lg overflow-hidden">
        <video
          ref={videoRef}
          src={videoUrl}
          className="w-full h-full object-contain"
          onTimeUpdate={handleTimeUpdate}
          onLoadedMetadata={handleLoadedMetadata}
          onEnded={() => setPlaying(false)}
          playsInline
          webkit-playsinline="true"
          preload="metadata"
          style={{ transform: 'none' }}
        />

        {/* Controls Overlay */}
        <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-black/90 to-transparent p-4 z-30">
          <div className="flex items-center gap-3">
            <button
              onClick={togglePlay}
              className="p-2 bg-white/20 hover:bg-white/30 rounded-full transition-colors"
            >
              {playing ? (
                <Pause className="w-5 h-5 text-white" />
              ) : (
                <Play className="w-5 h-5 text-white" />
              )}
            </button>

            <input
              type="range"
              min="0"
              max={duration || 0}
              value={currentTime}
              onChange={handleSeek}
              className="flex-1 h-2 bg-white/20 rounded-lg appearance-none cursor-pointer"
              style={{
                background: `linear-gradient(to right, #3b82f6 0%, #3b82f6 ${(currentTime / duration) * 100}%, rgba(255,255,255,0.2) ${(currentTime / duration) * 100}%, rgba(255,255,255,0.2) 100%)`
              }}
            />

            <span className="text-white text-sm font-mono">
              {Math.floor(currentTime)}s / {Math.floor(duration)}s
            </span>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-900 via-slate-800 to-slate-900 text-slate-100 font-sans">
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@300;400;600;700&family=Work+Sans:wght@300;400;500;600&display=swap');
        
        * {
          margin: 0;
          padding: 0;
          box-sizing: border-box;
        }
        
        body {
          font-family: 'Work Sans', sans-serif;
        }
        
        .title-font {
          font-family: 'Cormorant Garamond', serif;
        }
        
        @keyframes fadeIn {
          from { opacity: 0; transform: translateY(20px); }
          to { opacity: 1; transform: translateY(0); }
        }
        
        @keyframes slideIn {
          from { opacity: 0; transform: translateX(-20px); }
          to { opacity: 1; transform: translateX(0); }
        }
        
        .animate-fadeIn { animation: fadeIn 0.6s ease-out forwards; }
        .animate-slideIn { animation: slideIn 0.5s ease-out forwards; }
        
        .photo-card {
          transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
        }
        
        .photo-card:hover {
          transform: translateY(-4px);
          box-shadow: 0 20px 40px rgba(0, 0, 0, 0.4);
        }
        
        .btn {
          position: relative;
          overflow: hidden;
          transition: all 0.3s ease;
        }
        
        .btn:hover:not(:disabled) {
          transform: translateY(-2px);
          box-shadow: 0 10px 25px rgba(0, 0, 0, 0.3);
        }
        
        .gradient-border {
          position: relative;
          background: linear-gradient(135deg, rgba(147, 51, 234, 0.1), rgba(59, 130, 246, 0.1));
          border: 1px solid rgba(147, 51, 234, 0.3);
        }

        textarea { resize: vertical; }
        
        input[type="range"]::-webkit-slider-thumb {
          appearance: none;
          width: 14px;
          height: 14px;
          border-radius: 50%;
          background: #3b82f6;
          cursor: pointer;
        }
        
        input[type="range"]::-moz-range-thumb {
          width: 14px;
          height: 14px;
          border-radius: 50%;
          background: #3b82f6;
          cursor: pointer;
          border: none;
        }
      `}</style>

      <div className="min-h-screen">
        <header className="border-b border-slate-700/50 backdrop-blur-sm bg-slate-900/50 sticky top-0 z-50 animate-fadeIn">
          <div className="max-w-7xl mx-auto px-6 py-6">
            <div className="flex items-center justify-between flex-wrap gap-4">
              <div className="flex items-center gap-3">
                <div className="bg-gradient-to-br from-purple-500 to-blue-500 p-3 rounded-xl">
                  <Film className="w-6 h-6 text-white" />
                </div>
                <div>
                  <h1 className="title-font text-3xl font-bold text-white tracking-tight">
                    CineMotion Pro
                  </h1>
                  <p className="text-sm text-slate-400 font-light">Real Estate Video • Runway Gen-4 + Claude AI</p>
                </div>
              </div>

              <div className="flex gap-3 flex-wrap">
                <button
                  onClick={generateAllPrompts}
                  disabled={photos.length === 0}
                  className="btn flex items-center gap-2 px-6 py-3 bg-gradient-to-r from-purple-600 to-blue-600 text-white rounded-lg font-medium disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  <Sparkles className="w-5 h-5" />
                  Generate All Prompts
                </button>

                <button
                  onClick={generateAllVideos}
                  disabled={photos.length === 0 || Object.keys(generatedPrompts).length === 0}
                  className="btn flex items-center gap-2 px-6 py-3 bg-gradient-to-r from-green-600 to-emerald-600 text-white rounded-lg font-medium disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  <Film className="w-5 h-5" />
                  Generate All Videos
                </button>

                {photos.some(p => p.status === 'completed') && (
                  <button
                    onClick={downloadAllVideos}
                    className="btn flex items-center gap-2 px-6 py-3 bg-slate-700 hover:bg-slate-600 text-white rounded-lg font-medium"
                  >
                    <Download className="w-5 h-5" />
                    Download All
                  </button>
                )}
              </div>
            </div>
          </div>
        </header>

        <main className="max-w-7xl mx-auto px-6 py-12">
          {photos.length === 0 ? (
            <div className="animate-fadeIn">
              <div
                onClick={() => fileInputRef.current?.click()}
                className="gradient-border border-2 border-dashed rounded-2xl p-16 text-center cursor-pointer transition-all hover:border-purple-500/50"
              >
                <div className="flex flex-col items-center gap-6">
                  <div className="bg-gradient-to-br from-purple-500/20 to-blue-500/20 p-6 rounded-full">
                    <Upload className="w-12 h-12 text-purple-400" />
                  </div>
                  <div>
                    <h2 className="title-font text-3xl font-semibold text-white mb-3">
                      Upload Real Estate Photos
                    </h2>
                    <p className="text-slate-400 text-lg max-w-md mx-auto">
                      AI-powered video generation with editable prompts and custom durations
                    </p>
                  </div>
                  <button className="btn px-8 py-4 bg-gradient-to-r from-purple-600 to-blue-600 text-white rounded-xl font-medium text-lg">
                    Choose Photos
                  </button>
                </div>
              </div>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept="image/*"
                onChange={handleFileUpload}
                className="hidden"
              />
            </div>
          ) : (
            <div className="animate-fadeIn">
              <div className="mb-8 flex justify-between items-center">
                <button
                  onClick={() => fileInputRef.current?.click()}
                  className="btn flex items-center gap-2 px-6 py-3 bg-slate-700 hover:bg-slate-600 text-white rounded-lg font-medium"
                >
                  <Upload className="w-5 h-5" />
                  Add More Photos
                </button>
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  accept="image/*"
                  onChange={handleFileUpload}
                  className="hidden"
                />

                <div className="text-slate-400 text-sm">
                  {photos.filter(p => p.status === 'completed').length} / {photos.length} videos completed
                </div>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                {photos.map((photo, index) => (
                  <div
                    key={photo.id}
                    className="photo-card gradient-border rounded-2xl overflow-hidden animate-slideIn"
                    style={{ animationDelay: `${index * 0.1}s` }}
                  >
                    {/* Photo/Video Preview */}
                    <div className="relative aspect-video bg-slate-800">
                      {/* Toggle Button - Always visible */}
                      {photo.status === 'completed' && videoJobs[photo.id]?.videoUrl && (
                        <button
                          onClick={() => setShowVideoPlayer(prev => ({ ...prev, [photo.id]: !prev[photo.id] }))}
                          className="absolute top-16 left-4 z-20 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors text-sm font-medium shadow-lg flex items-center gap-2"
                        >
                          {showVideoPlayer[photo.id] ? (
                            <>
                              <Camera className="w-4 h-4" />
                              Show Photo
                            </>
                          ) : (
                            <>
                              <Play className="w-4 h-4" />
                              Play Video
                            </>
                          )}
                        </button>
                      )}

                      {/* Content - Video or Photo */}
                      {showVideoPlayer[photo.id] && videoJobs[photo.id]?.videoUrl ? (
                        <VideoPlayer videoUrl={videoJobs[photo.id].videoUrl} photoId={photo.id} />
                      ) : (
                        <>
                          <img
                            src={photo.preview}
                            alt={photo.file.name}
                            className="w-full h-full object-cover"
                          />
                          <div className="absolute inset-0 bg-gradient-to-t from-slate-900 via-transparent to-transparent opacity-60" />
                        </>
                      )}

                      {/* Status Badge */}
                      <div className="absolute top-4 left-4 z-10 flex items-center gap-2 px-3 py-2 bg-slate-900/80 rounded-lg backdrop-blur-sm">
                        {getStatusIcon(photo.status)}
                        <span className="text-sm font-medium capitalize">{photo.status}</span>
                      </div>

                      {/* Delete Button */}
                      <button
                        onClick={() => removePhoto(photo.id)}
                        className="absolute top-4 right-4 z-10 p-2 bg-red-500/80 hover:bg-red-500 text-white rounded-lg transition-colors"
                      >
                        <Trash2 className="w-5 h-5" />
                      </button>

                      {/* File Name - Hide when video player is showing */}
                      {!showVideoPlayer[photo.id] && (
                        <div className="absolute bottom-0 left-0 right-0 p-4 bg-gradient-to-t from-slate-900 to-transparent z-10">
                          <p className="text-sm text-white font-medium truncate">
                            {photo.file.name}
                          </p>
                        </div>
                      )}
                    </div>

                    <div className="p-6 bg-slate-800/50 backdrop-blur-sm">
                      {/* Duration Selector */}
                      <div className="mb-4">
                        <label className="text-sm font-medium text-slate-300 mb-2 block">Duration</label>
                        <div className="flex gap-2">
                          <button
                            onClick={() => updatePhotoDuration(photo.id, 5)}
                            disabled={photo.status === 'generating'}
                            className={`flex-1 py-2 rounded-lg transition-all ${photo.duration === 5
                              ? 'bg-blue-600 text-white'
                              : 'bg-slate-700/50 text-slate-300 hover:bg-slate-700'
                              } disabled:opacity-40`}
                          >
                            5 seconds
                          </button>
                          <button
                            onClick={() => updatePhotoDuration(photo.id, 10)}
                            disabled={photo.status === 'generating'}
                            className={`flex-1 py-2 rounded-lg transition-all ${photo.duration === 10
                              ? 'bg-blue-600 text-white'
                              : 'bg-slate-700/50 text-slate-300 hover:bg-slate-700'
                              } disabled:opacity-40`}
                          >
                            10 seconds
                          </button>
                        </div>
                      </div>

                      {/* Resolution Selector */}
                      <div className="mb-4">
                        <label className="flex items-center gap-2 text-sm font-medium text-slate-300 mb-2">
                          <Monitor className="w-4 h-4" />
                          Output Resolution
                        </label>
                        <div className="flex gap-2">
                          {['1080p', '720p', '360p'].map((res) => (
                            <button
                              key={res}
                              onClick={() => updatePhotoResolution(photo.id, res)}
                              disabled={photo.status === 'generating'}
                              className={`flex-1 py-2 rounded-lg transition-all text-sm ${(photo.resolution || '720p') === res
                                ? 'bg-blue-600 text-white'
                                : 'bg-slate-700/50 text-slate-300 hover:bg-slate-700'
                                } disabled:opacity-40`}
                            >
                              {res}
                            </button>
                          ))}
                        </div>
                      </div>

                      {/* Camera Movement */}
                      <div className="mb-4">
                        <label className="flex items-center gap-2 text-sm font-medium text-slate-300 mb-3">
                          <Camera className="w-4 h-4" />
                          Camera Movement
                        </label>
                        <div className="grid grid-cols-2 gap-2">
                          {cameraMovements.map((movement) => (
                            <button
                              key={movement.id}
                              onClick={() => updatePhotoMovement(photo.id, movement.id)}
                              disabled={photo.status === 'generating'}
                              className={`p-2 rounded-lg text-left transition-all text-xs ${photo.movement === movement.id
                                ? 'bg-gradient-to-r from-purple-600 to-blue-600 text-white'
                                : 'bg-slate-700/50 text-slate-300 hover:bg-slate-700'
                                } disabled:opacity-40`}
                            >
                              <div className="font-medium">{movement.name}</div>
                            </button>
                          ))}
                        </div>
                      </div>

                      {/* Prompt Section */}
                      <div className="mt-4">
                        <div className="flex items-center justify-between mb-2">
                          <label className="flex items-center gap-2 text-sm font-medium text-purple-400">
                            <Edit3 className="w-4 h-4" />
                            Prompt {generatingPrompts[photo.id] && '(Generating...)'}
                          </label>
                          <div className="flex items-center gap-2">
                            <span className={`text-xs ${(editingPrompts[photo.id] || generatedPrompts[photo.id] || '').length > 950
                              ? 'text-red-400 font-bold'
                              : 'text-slate-500'
                              }`}>
                              {(editingPrompts[photo.id] || generatedPrompts[photo.id] || '').length}/1000
                            </span>
                            {generatedPrompts[photo.id] && (
                              <button
                                onClick={() => regeneratePrompt(photo.id)}
                                disabled={generatingPrompts[photo.id]}
                                className="p-1 hover:bg-slate-700 rounded transition-colors"
                                title="Regenerate prompt"
                              >
                                <RefreshCw className={`w-4 h-4 text-purple-400 ${generatingPrompts[photo.id] ? 'animate-spin' : ''}`} />
                              </button>
                            )}
                          </div>
                        </div>

                        {!generatedPrompts[photo.id] ? (
                          <button
                            onClick={() => generatePromptForPhoto(photo)}
                            disabled={generatingPrompts[photo.id]}
                            className="w-full p-4 bg-slate-900/50 rounded-lg border border-purple-500/30 hover:border-purple-500/50 transition-colors disabled:opacity-60"
                          >
                            <div className="flex items-center justify-center gap-2 text-purple-400">
                              <Sparkles className="w-4 h-4" />
                              <span className="text-sm font-medium">
                                {generatingPrompts[photo.id] ? 'Generating...' : 'Generate AI Prompt'}
                              </span>
                            </div>
                          </button>
                        ) : (
                          <textarea
                            value={editingPrompts[photo.id] || generatedPrompts[photo.id]}
                            onChange={(e) => updatePrompt(photo.id, e.target.value)}
                            disabled={generatingPrompts[photo.id] || photo.status === 'generating'}
                            className="w-full p-3 bg-slate-900/50 rounded-lg border border-purple-500/30 text-sm text-slate-300 leading-relaxed min-h-[100px] max-h-[250px] focus:outline-none focus:border-purple-500/50 disabled:opacity-60"
                          />
                        )}
                      </div>

                      {/* Action Buttons */}
                      <div className="mt-4 flex gap-2">
                        {photo.status === 'idle' && generatedPrompts[photo.id] && (
                          <button
                            onClick={() => generateVideoForPhoto(photo)}
                            className="btn flex-1 flex items-center justify-center gap-2 px-4 py-2 bg-gradient-to-r from-green-600 to-emerald-600 text-white rounded-lg font-medium text-sm"
                          >
                            <Film className="w-4 h-4" />
                            Generate
                          </button>
                        )}
                        {photo.status === 'completed' && (
                          <>
                            <button
                              onClick={() => regenerateVideo(photo)}
                              className="btn flex items-center justify-center gap-2 px-4 py-2 bg-orange-600 hover:bg-orange-700 text-white rounded-lg font-medium text-sm"
                            >
                              <RotateCcw className="w-4 h-4" />
                              Regenerate
                            </button>
                            <button
                              onClick={() => downloadVideo(photo.id)}
                              className="btn flex-1 flex items-center justify-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg font-medium text-sm"
                            >
                              <Download className="w-4 h-4" />
                              Download
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="mt-16 p-8 bg-gradient-to-br from-purple-900/20 to-blue-900/20 rounded-2xl border border-purple-500/20 animate-fadeIn">
            <h3 className="title-font text-2xl font-semibold text-white mb-4">
              Features
            </h3>
            <div className="grid md:grid-cols-2 gap-4 text-slate-300 text-sm">
              <div>✓ AI-powered prompt generation with Claude Vision</div>
              <div>✓ Editable prompts before generation</div>
              <div>✓ 5 or 10 second video durations</div>
              <div>✓ 1080p, 720p, or 360p output resolution</div>
              <div>✓ 8 cinematic camera movements</div>
              <div>✓ Built-in video player with controls</div>
              <div>✓ Regenerate videos with modified prompts</div>
              <div>✓ Mobile-friendly downloads</div>
              <div>✓ Automatic file cleanup</div>
            </div>
          </div>
        </main>

        <footer className="border-t border-slate-700/50 mt-16 py-8">
          <div className="max-w-7xl mx-auto px-6 text-center text-slate-400 text-sm">
            <p>AI-Powered Real Estate Video • Claude Vision + Runway Gen-4 Turbo</p>
          </div>
        </footer>
      </div>
    </div>
  );
};

export default PhotoToVideoApp;
