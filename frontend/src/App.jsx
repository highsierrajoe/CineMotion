import React, { useEffect, useRef, useState } from 'react';
import {
  Camera, Upload, Trash2, Download, Film, Loader, CheckCircle, XCircle,
  Clock, RefreshCw, Edit3, Sparkles, Play, Pause, RotateCcw, Monitor, Moon, Timer,
} from 'lucide-react';
import { CAMERA_MOVES, TRANSITIONS, SEASON_PAIRS, FEATURES, FLAGSHIP_MODELS, DEFAULT_DURATION, resolutionsForModel, clampResolution, durationCapsForModel, clampDuration } from './catalog';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:3001/api';

const PhotoToVideoApp = () => {
  const [photos, setPhotos] = useState([]);
  const [generatedPrompts, setGeneratedPrompts] = useState({});
  const [editingPrompts, setEditingPrompts] = useState({});
  const [videoJobs, setVideoJobs] = useState({});
  const [generatingPrompts, setGeneratingPrompts] = useState({});
  const [showVideoPlayer, setShowVideoPlayer] = useState({});
  const [errors, setErrors] = useState({});
  const [defaults, setDefaults] = useState({
    model: 'kling-4.0',
    mode: 'pro',
    resolution: '1080p',
    duration: DEFAULT_DURATION,
  });
  const [modelDurations, setModelDurations] = useState(null);
  const fileInputRef = useRef(null);

  useEffect(() => {
    fetch(`${API_BASE_URL}/catalog`)
      .then((response) => response.json())
      .then((data) => {
        if (data.defaults) setDefaults((prev) => ({ ...prev, ...data.defaults }));
        if (data.modelDurations) setModelDurations(data.modelDurations);
      })
      .catch(() => {});
  }, []);

  const handleFileUpload = (event) => {
    const files = Array.from(event.target.files);
    const newPhotos = files.map((file, index) => ({
      id: Date.now() + index,
      file,
      preview: URL.createObjectURL(file),
      endFile: null,
      endPreview: null,
      feature: 'camera',
      movement: 'dolly-forward',
      transition: 'day-to-night',
      seasonPair: 'summer-autumn',
      workflow: 'single-frame',
      duration: clampDuration(defaults.model || 'kling-4.0', defaults.duration || DEFAULT_DURATION, modelDurations),
      resolution: clampResolution(defaults.model || 'kling-4.0', defaults.resolution || '1080p'),
      mode: defaults.mode || 'pro',
      model: defaults.model || 'kling-4.0',
      status: 'idle',
    }));
    setPhotos([...photos, ...newPhotos]);
  };

  const updatePhoto = (photoId, patch) => {
    setPhotos((prev) => prev.map((photo) => (photo.id === photoId ? { ...photo, ...patch } : photo)));
  };

  const removePhoto = (photoId) => {
    const photo = photos.find((item) => item.id === photoId);
    if (photo) {
      URL.revokeObjectURL(photo.preview);
      if (photo.endPreview) URL.revokeObjectURL(photo.endPreview);
    }
    setPhotos((prev) => prev.filter((item) => item.id !== photoId));
  };

  const setError = (photoId, message) => {
    setErrors((prev) => ({ ...prev, [photoId]: message }));
  };

  const generatePromptForPhoto = async (photo) => {
    setGeneratingPrompts((prev) => ({ ...prev, [photo.id]: true }));
    setError(photo.id, '');
    try {
      const formData = new FormData();
      formData.append('image', photo.file);
      formData.append('feature', photo.feature);
      formData.append('movement', photo.movement);
      formData.append('transition', photo.transition);
      formData.append('seasonPair', photo.seasonPair);
      formData.append('duration', String(clampDuration(photo.model, photo.duration, modelDurations)));
      formData.append('model', photo.model);

      const response = await fetch(`${API_BASE_URL}/generate-prompt`, {
        method: 'POST',
        body: formData,
      });
      const result = await response.json();
      if (!response.ok || !result.prompt) {
        throw new Error(result.error || 'Prompt generation failed');
      }
      setGeneratedPrompts((prev) => ({ ...prev, [photo.id]: result.prompt }));
      setEditingPrompts((prev) => ({ ...prev, [photo.id]: result.prompt }));
    } catch (error) {
      setError(photo.id, error.message);
    } finally {
      setGeneratingPrompts((prev) => ({ ...prev, [photo.id]: false }));
    }
  };

  const applyTemplatePrompt = async (photo) => {
    setError(photo.id, '');
    try {
      const response = await fetch(`${API_BASE_URL}/template-prompt`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          feature: photo.feature,
          movement: photo.movement,
          transition: photo.transition,
          seasonPair: photo.seasonPair,
          duration: clampDuration(photo.model, photo.duration, modelDurations),
          hasEndFrame: Boolean(photo.endFile) || photo.workflow === 'two-frame',
        }),
      });
      const result = await response.json();
      if (!result.prompt) throw new Error(result.error || 'Template prompt failed');
      setGeneratedPrompts((prev) => ({ ...prev, [photo.id]: result.prompt }));
      setEditingPrompts((prev) => ({ ...prev, [photo.id]: result.prompt }));
    } catch (error) {
      setError(photo.id, error.message);
    }
  };

  const generateAllPrompts = async () => {
    for (const photo of photos) {
      if (!generatedPrompts[photo.id]) {
        await generatePromptForPhoto(photo);
      }
    }
  };

  const updatePrompt = (photoId, newPrompt) => {
    setEditingPrompts((prev) => ({ ...prev, [photoId]: newPrompt }));
    setGeneratedPrompts((prev) => ({ ...prev, [photoId]: newPrompt }));
  };

  const buildVideoForm = (photo) => {
    const formData = new FormData();
    formData.append('image', photo.file);
    if (photo.endFile) formData.append('endImage', photo.endFile);
    formData.append('prompt', generatedPrompts[photo.id]);
    formData.append('feature', photo.feature);
    formData.append('movement', photo.movement);
    formData.append('transition', photo.transition);
    formData.append('seasonPair', photo.seasonPair);
    formData.append('workflow', photo.workflow);
    formData.append('duration', String(clampDuration(photo.model, photo.duration, modelDurations)));
    formData.append('resolution', photo.resolution);
    formData.append('mode', photo.mode);
    formData.append('model', photo.model);
    return formData;
  };

  const generateVideoForPhoto = async (photo, regenerate = false) => {
    const prompt = generatedPrompts[photo.id];
    if (!prompt) {
      setError(photo.id, 'Generate or apply a prompt first.');
      return;
    }
    setError(photo.id, '');
    updatePhoto(photo.id, { status: 'generating' });
    try {
      const response = await fetch(`${API_BASE_URL}/${regenerate ? 'regenerate-video' : 'generate-video'}`, {
        method: 'POST',
        body: buildVideoForm(photo),
      });
      const result = await response.json();
      if (!response.ok || !result.jobId) {
        throw new Error(result.error || 'Video generation failed');
      }
      setVideoJobs((prev) => ({
        ...prev,
        [photo.id]: { jobId: result.jobId, status: 'processing', photoId: photo.id, progress: 10 },
      }));
      pollJobStatus(photo.id, result.jobId);
    } catch (error) {
      updatePhoto(photo.id, { status: 'failed' });
      setError(photo.id, error.message);
    }
  };

  const pollJobStatus = (photoId, jobId) => {
    const checkStatus = async () => {
      try {
        const response = await fetch(`${API_BASE_URL}/status/${jobId}`);
        const result = await response.json();
        setVideoJobs((prev) => ({
          ...prev,
          [photoId]: {
            ...prev[photoId],
            status: result.status,
            videoUrl: result.videoUrl,
            error: result.error,
            progress: result.progress,
          },
        }));
        if (result.status === 'completed') {
          updatePhoto(photoId, { status: 'completed' });
          setShowVideoPlayer((prev) => ({ ...prev, [photoId]: true }));
          return true;
        }
        if (result.status === 'failed') {
          updatePhoto(photoId, { status: 'failed' });
          setError(photoId, result.error || 'Generation failed');
          return true;
        }
        return false;
      } catch (error) {
        setError(photoId, error.message);
        return false;
      }
    };

    const interval = setInterval(async () => {
      const shouldStop = await checkStatus();
      if (shouldStop) clearInterval(interval);
    }, 4000);
    checkStatus();
  };

  const generateAllVideos = async () => {
    for (const photo of photos) {
      if (generatedPrompts[photo.id] && photo.status !== 'completed' && photo.status !== 'generating') {
        await generateVideoForPhoto(photo);
      }
    }
  };

  const downloadVideo = async (photoId) => {
    const job = videoJobs[photoId];
    if (!job?.jobId) return;
    try {
      const response = await fetch(`${API_BASE_URL}/download/${job.jobId}`);
      if (!response.ok) throw new Error('Download failed');
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `cinemotion-video-${photoId}.mp4`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (error) {
      setError(photoId, error.message);
    }
  };

  const downloadAllVideos = async () => {
    for (const photo of photos) {
      if (photo.status === 'completed') await downloadVideo(photo.id);
    }
  };

  const getStatusIcon = (status) => {
    switch (status) {
      case 'completed': return <CheckCircle className="w-5 h-5 text-green-400" />;
      case 'failed': return <XCircle className="w-5 h-5 text-red-400" />;
      case 'generating': return <Loader className="w-5 h-5 text-blue-400 animate-spin" />;
      default: return <Clock className="w-5 h-5 text-gray-400" />;
    }
  };

  const VideoPlayer = ({ videoUrl }) => {
    const videoRef = useRef(null);
    const [playing, setPlaying] = useState(false);
    const [currentTime, setCurrentTime] = useState(0);
    const [duration, setDuration] = useState(0);

    return (
      <div className="relative aspect-video bg-black rounded-lg overflow-hidden">
        <video
          ref={videoRef}
          src={videoUrl}
          className="w-full h-full object-contain"
          onTimeUpdate={() => setCurrentTime(videoRef.current?.currentTime || 0)}
          onLoadedMetadata={() => setDuration(videoRef.current?.duration || 0)}
          onEnded={() => setPlaying(false)}
          playsInline
          preload="metadata"
        />
        <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-black/90 to-transparent p-4 z-30">
          <div className="flex items-center gap-3">
            <button
              onClick={() => {
                if (playing) videoRef.current?.pause();
                else videoRef.current?.play();
                setPlaying(!playing);
              }}
              className="p-2 bg-white/20 hover:bg-white/30 rounded-full"
            >
              {playing ? <Pause className="w-5 h-5 text-white" /> : <Play className="w-5 h-5 text-white" />}
            </button>
            <input
              type="range"
              min="0"
              max={duration || 0}
              value={currentTime}
              onChange={(e) => {
                const next = parseFloat(e.target.value);
                if (videoRef.current) videoRef.current.currentTime = next;
                setCurrentTime(next);
              }}
              className="flex-1 h-2 bg-white/20 rounded-lg appearance-none cursor-pointer"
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
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: 'Work Sans', sans-serif; }
        .title-font { font-family: 'Cormorant Garamond', serif; }
        .photo-card { transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1); }
        .photo-card:hover { transform: translateY(-4px); box-shadow: 0 20px 40px rgba(0, 0, 0, 0.4); }
        .btn { transition: all 0.3s ease; }
        .gradient-border {
          background: linear-gradient(135deg, rgba(147, 51, 234, 0.1), rgba(59, 130, 246, 0.1));
          border: 1px solid rgba(147, 51, 234, 0.3);
        }
        textarea { resize: vertical; }
      `}</style>

      <header className="border-b border-slate-700/50 backdrop-blur-sm bg-slate-900/50 sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 py-6">
          <div className="flex items-center justify-between flex-wrap gap-4">
            <div className="flex items-center gap-3">
              <div className="bg-gradient-to-br from-purple-500 to-blue-500 p-3 rounded-xl">
                <Film className="w-6 h-6 text-white" />
              </div>
              <div>
                <h1 className="title-font text-3xl font-bold text-white tracking-tight">CineMotion Pro</h1>
                <p className="text-sm text-slate-400 font-light">High Sierra Media • Kling AI + Claude Vision</p>
              </div>
            </div>
            <div className="flex gap-3 flex-wrap">
              <button onClick={generateAllPrompts} disabled={photos.length === 0} className="btn flex items-center gap-2 px-6 py-3 bg-gradient-to-r from-purple-600 to-blue-600 text-white rounded-lg font-medium disabled:opacity-40">
                <Sparkles className="w-5 h-5" /> Generate All Prompts
              </button>
              <button onClick={generateAllVideos} disabled={photos.length === 0 || Object.keys(generatedPrompts).length === 0} className="btn flex items-center gap-2 px-6 py-3 bg-gradient-to-r from-green-600 to-emerald-600 text-white rounded-lg font-medium disabled:opacity-40">
                <Film className="w-5 h-5" /> Generate All Videos
              </button>
              {photos.some((photo) => photo.status === 'completed') && (
                <button onClick={downloadAllVideos} className="btn flex items-center gap-2 px-6 py-3 bg-slate-700 hover:bg-slate-600 text-white rounded-lg font-medium">
                  <Download className="w-5 h-5" /> Download All
                </button>
              )}
            </div>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 py-12">
        {photos.length === 0 ? (
          <div onClick={() => fileInputRef.current?.click()} className="gradient-border border-2 border-dashed rounded-2xl p-16 text-center cursor-pointer">
            <div className="flex flex-col items-center gap-6">
              <div className="bg-gradient-to-br from-purple-500/20 to-blue-500/20 p-6 rounded-full">
                <Upload className="w-12 h-12 text-purple-400" />
              </div>
              <div>
                <h2 className="title-font text-3xl font-semibold text-white mb-3">Upload Real Estate Photos</h2>
                <p className="text-slate-400 text-lg max-w-xl mx-auto">
                  Camera moves, AI transitions, and interior shadow timelapse with Kling start/end frames
                </p>
              </div>
              <button className="btn px-8 py-4 bg-gradient-to-r from-purple-600 to-blue-600 text-white rounded-xl font-medium text-lg">Choose Photos</button>
            </div>
            <input ref={fileInputRef} type="file" multiple accept="image/*" onChange={handleFileUpload} className="hidden" />
          </div>
        ) : (
          <div>
            <div className="mb-8 flex justify-between items-center">
              <button onClick={() => fileInputRef.current?.click()} className="btn flex items-center gap-2 px-6 py-3 bg-slate-700 hover:bg-slate-600 text-white rounded-lg font-medium">
                <Upload className="w-5 h-5" /> Add More Photos
              </button>
              <input ref={fileInputRef} type="file" multiple accept="image/*" onChange={handleFileUpload} className="hidden" />
              <div className="text-slate-400 text-sm">
                {photos.filter((photo) => photo.status === 'completed').length} / {photos.length} videos completed
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
              {photos.map((photo) => (
                <div key={photo.id} className="photo-card gradient-border rounded-2xl overflow-hidden">
                  <div className="relative aspect-video bg-slate-800">
                    {photo.status === 'completed' && videoJobs[photo.id]?.videoUrl && (
                      <button
                        onClick={() => setShowVideoPlayer((prev) => ({ ...prev, [photo.id]: !prev[photo.id] }))}
                        className="absolute top-16 left-4 z-20 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg text-sm font-medium"
                      >
                        {showVideoPlayer[photo.id] ? 'Show Photo' : 'Play Video'}
                      </button>
                    )}
                    {showVideoPlayer[photo.id] && videoJobs[photo.id]?.videoUrl ? (
                      <VideoPlayer videoUrl={videoJobs[photo.id].videoUrl} />
                    ) : (
                      <img src={photo.preview} alt={photo.file.name} className="w-full h-full object-cover" />
                    )}
                    <div className="absolute top-4 left-4 z-10 flex items-center gap-2 px-3 py-2 bg-slate-900/80 rounded-lg">
                      {getStatusIcon(photo.status)}
                      <span className="text-sm font-medium capitalize">{photo.status}</span>
                      {videoJobs[photo.id]?.progress != null && photo.status === 'generating' && (
                        <span className="text-xs text-slate-300">{videoJobs[photo.id].progress}%</span>
                      )}
                    </div>
                    <button onClick={() => removePhoto(photo.id)} className="absolute top-4 right-4 z-10 p-2 bg-red-500/80 hover:bg-red-500 text-white rounded-lg">
                      <Trash2 className="w-5 h-5" />
                    </button>
                  </div>

                  <div className="p-6 bg-slate-800/50">
                    <div className="mb-4">
                      <label className="text-sm font-medium text-slate-300 mb-2 block">Feature</label>
                      <div className="grid grid-cols-3 gap-2">
                        {FEATURES.map((feature) => (
                          <button
                            key={feature.id}
                            onClick={() => updatePhoto(photo.id, { feature: feature.id })}
                            className={`py-2 rounded-lg text-sm ${photo.feature === feature.id ? 'bg-blue-600 text-white' : 'bg-slate-700/50 text-slate-300'}`}
                          >
                            {feature.name}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-3 mb-4">
                      <div>
                        <label className="text-sm font-medium text-slate-300 mb-2 block">
                          Duration ({durationCapsForModel(photo.model, modelDurations).label})
                        </label>
                        <input
                          type="number"
                          min={durationCapsForModel(photo.model, modelDurations).minDuration}
                          max={durationCapsForModel(photo.model, modelDurations).maxDuration}
                          step={1}
                          value={photo.duration}
                          onChange={(event) => {
                            const next = event.target.value;
                            if (next === '') {
                              updatePhoto(photo.id, { duration: '' });
                              return;
                            }
                            updatePhoto(photo.id, { duration: Number.parseInt(next, 10) });
                          }}
                          onBlur={() => updatePhoto(photo.id, { duration: clampDuration(photo.model, photo.duration, modelDurations) })}
                          className="w-full py-2 px-3 rounded-lg bg-slate-700/50 text-slate-100"
                        />
                      </div>
                      <div>
                        <label className="flex items-center gap-2 text-sm font-medium text-slate-300 mb-2"><Monitor className="w-4 h-4" /> Resolution</label>
                        <div className="flex gap-2">
                          {resolutionsForModel(photo.model).map((res) => (
                            <button key={res} onClick={() => updatePhoto(photo.id, { resolution: res })} className={`flex-1 py-2 rounded-lg text-sm ${photo.resolution === res ? 'bg-blue-600' : 'bg-slate-700/50'}`}>
                              {res === '480p' ? '480p draft' : res}
                            </button>
                          ))}
                        </div>
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-3 mb-4">
                      <div>
                        <label className="text-sm font-medium text-slate-300 mb-2 block">Mode</label>
                        <div className="flex gap-2">
                          {['standard', 'pro'].map((mode) => (
                            <button key={mode} onClick={() => updatePhoto(photo.id, { mode })} className={`flex-1 py-2 rounded-lg capitalize ${photo.mode === mode ? 'bg-blue-600' : 'bg-slate-700/50'}`}>
                              {mode}
                            </button>
                          ))}
                        </div>
                      </div>
                      <div>
                        <label className="text-sm font-medium text-slate-300 mb-2 block">Kling Model</label>
                        <select
                          value={photo.model}
                          onChange={(e) => {
                            const model = e.target.value;
                            updatePhoto(photo.id, {
                              model,
                              resolution: clampResolution(model, photo.resolution),
                              duration: clampDuration(model, photo.duration, modelDurations),
                            });
                          }}
                          className="w-full py-2 px-3 rounded-lg bg-slate-700/50 text-slate-100"
                        >
                          {[...FLAGSHIP_MODELS, 'kling-3.0', 'kling-v3', 'kling-2.6'].map((model) => (
                            <option key={model} value={model}>{model}</option>
                          ))}
                        </select>
                      </div>
                    </div>

                    {photo.feature === 'camera' && (
                      <div className="mb-4">
                        <label className="flex items-center gap-2 text-sm font-medium text-slate-300 mb-3"><Camera className="w-4 h-4" /> Camera Movement</label>
                        <div className="grid grid-cols-2 gap-2">
                          {CAMERA_MOVES.map((movement) => (
                            <button
                              key={movement.id}
                              onClick={() => updatePhoto(photo.id, { movement: movement.id })}
                              className={`p-2 rounded-lg text-left text-xs ${photo.movement === movement.id ? 'bg-gradient-to-r from-purple-600 to-blue-600 text-white' : 'bg-slate-700/50 text-slate-300'}`}
                            >
                              <div className="font-medium">{movement.name}</div>
                              <div className="opacity-70">{movement.description}</div>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {photo.feature === 'transition' && (
                      <div className="mb-4">
                        <label className="flex items-center gap-2 text-sm font-medium text-slate-300 mb-3"><Moon className="w-4 h-4" /> AI Transition</label>
                        <div className="grid grid-cols-2 gap-2 mb-3">
                          {TRANSITIONS.map((transition) => (
                            <button
                              key={transition.id}
                              onClick={() => updatePhoto(photo.id, { transition: transition.id })}
                              className={`p-2 rounded-lg text-left text-xs ${photo.transition === transition.id ? 'bg-gradient-to-r from-purple-600 to-blue-600 text-white' : 'bg-slate-700/50 text-slate-300'}`}
                            >
                              <div className="font-medium">{transition.name}</div>
                              <div className="opacity-70">{transition.description}</div>
                            </button>
                          ))}
                        </div>
                        {photo.transition === 'seasons' && (
                          <select
                            value={photo.seasonPair}
                            onChange={(e) => updatePhoto(photo.id, { seasonPair: e.target.value })}
                            className="w-full mb-3 py-2 px-3 rounded-lg bg-slate-700/50"
                          >
                            {SEASON_PAIRS.map((pair) => <option key={pair.id} value={pair.id}>{pair.name}</option>)}
                          </select>
                        )}
                        <div className="flex gap-2 mb-3">
                          {[
                            { id: 'single-frame', name: 'Single frame' },
                            { id: 'generated-end-frame', name: 'Generate end frame' },
                            { id: 'two-frame', name: 'Upload after frame' },
                          ].map((workflow) => (
                            <button
                              key={workflow.id}
                              onClick={() => updatePhoto(photo.id, { workflow: workflow.id })}
                              className={`flex-1 py-2 rounded-lg text-xs ${photo.workflow === workflow.id ? 'bg-blue-600' : 'bg-slate-700/50'}`}
                            >
                              {workflow.name}
                            </button>
                          ))}
                        </div>
                        {photo.workflow === 'two-frame' && (
                          <label className="block text-sm text-slate-300">
                            After frame
                            <input
                              type="file"
                              accept="image/*"
                              className="mt-2 block w-full text-sm"
                              onChange={(e) => {
                                const file = e.target.files?.[0];
                                if (!file) return;
                                if (photo.endPreview) URL.revokeObjectURL(photo.endPreview);
                                updatePhoto(photo.id, { endFile: file, endPreview: URL.createObjectURL(file) });
                              }}
                            />
                          </label>
                        )}
                        {photo.endPreview && <img src={photo.endPreview} alt="After frame" className="mt-3 w-full h-28 object-cover rounded-lg" />}
                      </div>
                    )}

                    {photo.feature === 'timelapse' && (
                      <div className="mb-4 p-3 rounded-lg bg-slate-900/40 text-sm text-slate-300 flex gap-2">
                        <Timer className="w-4 h-4 mt-0.5 text-purple-400" />
                        Locked-camera interior timelapse with window light and shadows moving across the room.
                      </div>
                    )}

                    {errors[photo.id] && (
                      <div className="mb-3 p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-sm text-red-300">
                        {errors[photo.id]}
                      </div>
                    )}

                    <div className="mt-4">
                      <div className="flex items-center justify-between mb-2">
                        <label className="flex items-center gap-2 text-sm font-medium text-purple-400">
                          <Edit3 className="w-4 h-4" /> Prompt {generatingPrompts[photo.id] && '(Generating...)'}
                        </label>
                        {generatedPrompts[photo.id] && (
                          <button onClick={() => generatePromptForPhoto(photo)} className="px-2 py-1 hover:bg-slate-700 rounded text-xs text-purple-300 flex items-center gap-1">
                            <RefreshCw className={`w-4 h-4 text-purple-400 ${generatingPrompts[photo.id] ? 'animate-spin' : ''}`} />
                            Regenerate
                          </button>
                        )}
                      </div>
                      {!generatedPrompts[photo.id] ? (
                        <div className="grid grid-cols-2 gap-2">
                          <button onClick={() => generatePromptForPhoto(photo)} disabled={generatingPrompts[photo.id]} className="p-4 bg-slate-900/50 rounded-lg border border-purple-500/30 text-purple-400 text-sm">
                            {generatingPrompts[photo.id] ? 'Generating...' : 'Generate AI Prompt'}
                          </button>
                          <button onClick={() => applyTemplatePrompt(photo)} className="p-4 bg-slate-900/50 rounded-lg border border-slate-600 text-slate-300 text-sm">
                            Use Template Prompt
                          </button>
                        </div>
                      ) : (
                        <textarea
                          value={editingPrompts[photo.id] || generatedPrompts[photo.id]}
                          onChange={(e) => updatePrompt(photo.id, e.target.value)}
                          className="w-full p-3 bg-slate-900/50 rounded-lg border border-purple-500/30 text-sm text-slate-300 min-h-[100px]"
                        />
                      )}
                    </div>

                    <div className="mt-4 flex gap-2">
                      {photo.status === 'idle' && generatedPrompts[photo.id] && (
                        <button onClick={() => generateVideoForPhoto(photo)} className="btn flex-1 flex items-center justify-center gap-2 px-4 py-2 bg-gradient-to-r from-green-600 to-emerald-600 text-white rounded-lg font-medium text-sm">
                          <Film className="w-4 h-4" /> Generate
                        </button>
                      )}
                      {photo.status === 'completed' && (
                        <>
                          <button onClick={() => generateVideoForPhoto(photo, true)} className="btn flex items-center justify-center gap-2 px-4 py-2 bg-orange-600 text-white rounded-lg text-sm">
                            <RotateCcw className="w-4 h-4" /> Regenerate
                          </button>
                          <button onClick={() => downloadVideo(photo.id)} className="btn flex-1 flex items-center justify-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg text-sm">
                            <Download className="w-4 h-4" /> Download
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
      </main>
    </div>
  );
};

export default PhotoToVideoApp;
