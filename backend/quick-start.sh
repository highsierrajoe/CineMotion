#!/bin/bash

# CineMotion Pro - Quick Start Setup Script
# This script automates the backend server setup

echo "🎬 CineMotion Pro - Automated Setup"
echo "===================================="
echo ""

# Check if Node.js is installed
if ! command -v node &> /dev/null; then
    echo "❌ Node.js is not installed!"
    echo "Please install Node.js 18+ first:"
    echo "curl -fsSL https://deb.nodesource.com/setup_20.x | sudo bash -"
    echo "sudo apt install -y nodejs"
    exit 1
fi

echo "✅ Node.js $(node --version) detected"
echo "✅ npm $(npm --version) detected"
echo ""

# Create backend directory
echo "📁 Creating backend directory..."
mkdir -p ~/cinemation-backend
cd ~/cinemation-backend

# Check if server.js exists
if [ ! -f "server.js" ]; then
    echo "⚠️  server.js not found in current directory"
    echo "Please copy server.js to ~/cinemation-backend/"
    echo ""
    echo "Current directory: $(pwd)"
    echo "Files needed:"
    echo "  - server.js"
    echo "  - package.json (from package-backend.json)"
    echo "  - .env.example"
    exit 1
fi

# Create package.json if it doesn't exist
if [ ! -f "package.json" ]; then
    if [ -f "package-backend.json" ]; then
        echo "📝 Copying package-backend.json to package.json..."
        cp package-backend.json package.json
    else
        echo "❌ package.json or package-backend.json not found!"
        exit 1
    fi
fi

# Install dependencies
echo "📦 Installing dependencies..."
npm install

if [ $? -ne 0 ]; then
    echo "❌ Failed to install dependencies"
    exit 1
fi

echo "✅ Dependencies installed"

# Create .env file if it doesn't exist
if [ ! -f ".env" ]; then
    if [ -f ".env.example" ]; then
        echo "🔧 Creating .env file..."
        cp .env.example .env
        echo "⚠️  Please edit .env and add your API keys:"
        echo "   nano .env"
    else
        echo "⚠️  .env.example not found, creating basic .env..."
        cat > .env << EOF
PORT=3001
REPLICATE_API_KEY=your_key_here
RUNWAY_API_KEY=your_key_here
LUMA_API_KEY=your_key_here
EOF
    fi
fi

# Create uploads directory
echo "📁 Creating uploads directory..."
mkdir -p uploads

echo ""
echo "✅ Setup complete!"
echo ""
echo "📝 Next steps:"
echo "   1. Edit .env and add your API keys:"
echo "      nano ~/cinemation-backend/.env"
echo ""
echo "   2. Start the backend server:"
echo "      cd ~/cinemation-backend"
echo "      npm start"
echo ""
echo "   3. In another terminal, start the frontend:"
echo "      cd ~/cinemation-app"
echo "      npm run dev -- --host"
echo ""
echo "   4. Open your browser:"
echo "      http://$(hostname -I | awk '{print $1}'):5173"
echo ""
echo "🎬 Ready to generate videos!"
