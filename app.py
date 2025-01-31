from flask import Flask, jsonify, render_template, request, send_file
import subprocess
import os
import io
import uuid
import base64
from tempfile import TemporaryDirectory

app = Flask(__name__)

def convert_video_to_gif(input_path, fps=8, scale=500):
    command = [
        "ffmpeg",
        "-hwaccel", "cuda",  # Use GPU acceleration if available
        "-i", input_path,
        "-vf", f"fps={fps},scale={scale}:-1:flags=lanczos",
        "-b:v", "100k",  # Lower bitrate for smaller file size
        "-preset", "slow",  # Optimize compression
        "-crf", "35",  # High CRF (lower quality, smaller size)
        "-loop", "0",
        "-f", "gif",
        "-"
    ]
    
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise Exception(f"FFmpeg error: {result.stderr.decode()}")
    return result.stdout


@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/process', methods=['POST'])
def process():
    try:
        if 'file' not in request.files:
            return jsonify({'error': 'No file uploaded'}), 400
        
        file = request.files['file']
        fps = request.form.get('fps', 8, type=int)
        scale = request.form.get('scale', 500, type=int)
        
        if file.filename == '':
            return jsonify({'error': 'No selected file'}), 400

        with TemporaryDirectory() as temp_dir:
            input_path = os.path.join(temp_dir, "input")
            file.save(input_path)
            
            gif_data = convert_video_to_gif(input_path, fps, scale)
            return jsonify({
                'gif_data': base64.b64encode(gif_data).decode('utf-8'),
                'mime_type': 'image/gif'
            })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/download', methods=['POST'])
def download():
    try:
        gif_data = base64.b64decode(request.json.get('gif_data', ''))
        return send_file(
            io.BytesIO(gif_data),
            mimetype='image/gif',
            as_attachment=True,
            download_name='compressed.gif'
        )
    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True)