# MirrorX Examples & Development Scripts

This directory contains example scripts and development tools for MirrorX.

## Development Scripts

### Linux/macOS/WSL

```bash
# Start development environment
./start-dev.sh

# Stop development environment
./stop-dev.sh
```

### Windows

```cmd
# Start development environment
start-dev.bat

# Stop development environment
stop-dev.bat
```

## What the scripts do

1. **Check dependencies** - Verify Python 3.11+ and Node.js 18+ are installed
2. **Setup backend** - Create Python virtual environment and install dependencies
3. **Setup frontend** - Install Node.js dependencies (if needed)
4. **Start services**:
   - Backend: http://localhost:8000 (FastAPI with uvicorn)
   - Frontend: http://localhost:3000 (Vite dev server)
   - API Docs: http://localhost:8000/docs
5. **Open browser** - Automatically opens http://localhost:3000

## API Examples

See `curl-examples.sh` for command-line API usage examples:

```bash
# Run API examples
./curl-examples.sh
```

## Environment Variables

The scripts use these default environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `LOG_LEVEL` | `INFO` | Backend logging level |
| `PORT` | `3000` | Frontend dev server port |

You can customize these in the scripts or create a `.env` file in the backend directory.

## Troubleshooting

### Backend won't start
- Check Python is in PATH: `python --version`
- Verify dependencies: `pip install -r backend/requirements.txt`
- Check port 8000 is not in use

### Frontend won't start
- Check Node.js is in PATH: `node --version`
- Verify dependencies: `cd frontend && npm install`
- Check port 3000 is not in use

### Virtual environment creation fails (Linux/WSL)
- Copy project to native Linux filesystem (not NTFS mounted drive)
- Or use `python -m venv --copies venv`