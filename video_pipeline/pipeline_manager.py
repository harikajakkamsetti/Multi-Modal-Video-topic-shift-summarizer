import json
from pathlib import Path
from datetime import datetime

from .frame_captioner import FrameCaptioner
from .image import match_topic_to_frame
from .video_loader import VideoLoader
from .frame_extractor import FrameExtractor
from .scene_detector import SceneDetector
from .object_detector import ObjectDetector
from .audio_extractor import AudioExtractor
from .speech_to_text import SpeechToText
from .embedding_engine import EmbeddingEngine
from .summarizer import AISummarizer


def to_web_path(file_path: str) -> str:
    if not file_path:
        return ""

    normalized = str(file_path).replace("\\", "/")
    marker = "/outputs/"

    idx = normalized.find(marker)
    if idx != -1:
        return normalized[idx:]

    idx = normalized.find("outputs/")
    if idx != -1:
        return "/" + normalized[idx:]

    return normalized


class VideoPipeline:
    def __init__(self, output_base="outputs"):
        self.output_base = Path(output_base)
        self.output_base.mkdir(parents=True, exist_ok=True)

        # Initialize modules
        self.loader = VideoLoader(output_dir=self.output_base / "raw")
        self.frame_extractor = FrameExtractor(output_dir=self.output_base / "frames")
        self.scene_detector = SceneDetector()
        self.object_detector = ObjectDetector()
        self.audio_extractor = AudioExtractor(output_dir=self.output_base / "audio")
        self.stt = SpeechToText()
        self.frame_captioner = FrameCaptioner()
        self.embedder = EmbeddingEngine()
        self.summarizer = AISummarizer()

    def process(self, source: str, video_id: str, status_callback=None) -> dict:
        """Runs the full pipeline on a video source."""
        results = {
            "video_id": video_id,
            "source": source,
            "timestamp": datetime.now().isoformat(),
            "status": "starting",
            "status_msg": "Starting..."
        }

        def update_status(msg):
            print(f"[{video_id}] {msg}")
            if status_callback:
                status_callback(msg)
            results["status_msg"] = msg

        try:
            # 1. Load / Download video
            update_status("Downloading/Loading video...")
            print(f"[DEBUG] Starting video load for: {source}")
            video_path = self.loader.load_video(source)
            print(f"[DEBUG] Video loaded successfully: {video_path}")
            results["video_path"] = str(video_path)

            # 2. Scene detection
            update_status("Detecting scenes...")
            print("[DEBUG] Starting scene detection...")
            scenes = self.scene_detector.detect_scenes(video_path)
            print(f"[DEBUG] Scene detection completed: {len(scenes)} scenes")
            results["scenes"] = scenes

            # 3. Frame extraction
            update_status("Extracting and sampling frames...")
            print("[DEBUG] Starting frame extraction...")
            frames = self.frame_extractor.extract_frames(
                video_path,
                frames_per_second=5,
                max_frames=30
            )
            print(f"[DEBUG] Frame extraction completed: {len(frames)} frames")
            results["frames"] = frames

            # 3.1 Frame captioning
            frame_data = []
            for frame in frames:
                try:
                    if not isinstance(frame, str):
                        print(f"⚠️ Skipping invalid frame path: {frame}")
                        continue

                    caption = self.frame_captioner.caption_frame(frame)
                    frame_data.append({
                        "frame_path": frame,
                        "caption": caption if caption else ""
                    })
                except Exception as e:
                    print(f"⚠️ Captioning failed for {frame}: {e}")
                    frame_data.append({
                        "frame_path": frame,
                        "caption": ""
                    })

            results["frame_data"] = frame_data

            # 3.2 Caption embeddings
            captions = [item["caption"] for item in frame_data if item.get("caption")]
            if captions:
                caption_embeddings = self.embedder.get_embeddings(captions)
            else:
                print("⚠️ No captions available for embeddings")
                caption_embeddings = []

            results["caption_embeddings_count"] = len(caption_embeddings)

            # 4. Object detection
            update_status(f"Running YOLOv8 Object Detection on {len(frames)} frames...")
            print("[DEBUG] Starting object detection...")
            objects = self.object_detector.detect_objects(frames)
            print("[DEBUG] Object detection completed")
            results["objects"] = objects

            # 5. Audio extraction
            update_status("Extracting audio stream...")
            print("[DEBUG] Starting audio extraction...")
            audio_path = self.audio_extractor.extract_audio(video_path)
            print(f"[DEBUG] Audio extraction completed: {audio_path}")
            results["audio_path"] = str(audio_path)

            # 6. Speech-to-text
            update_status("Transcribing speech (Whisper AI)...")
            print("[DEBUG] Starting speech transcription...")
            transcript = self.stt.transcribe(audio_path)

            if not isinstance(transcript, dict):
                transcript = {"text": "", "segments": []}

            print(f"[DEBUG] Transcription completed, text length: {len(transcript.get('text', ''))}")
            results["transcript"] = transcript

            # 6.5 Topic segmentation
            update_status("Detecting topic shifts using embeddings...")
            print("[DEBUG] Starting topic segmentation...")

            segments = transcript.get("segments", [])
            valid_segments = []
            texts = []

            for seg in segments:
                seg_text = seg.get("text", "").strip()
                if seg_text:
                    valid_segments.append(seg)
                    texts.append(seg_text)

            topics = []

            if len(texts) == 0:
                print("[DEBUG] No transcript text available for topic detection")
            elif len(texts) == 1:
                topics.append({
                    "topic": "Topic 1",
                    "start_time": valid_segments[0].get("start", 0),
                    "end_time": valid_segments[0].get("end", 0),
                    "text": texts[0]
                })
            else:
                embeddings = self.embedder.get_embeddings(texts)
                threshold = 0.1
                start_idx = 0

                for i in range(1, len(embeddings)):
                    sim = self.embedder.compute_similarity(
                        embeddings[i - 1],
                        embeddings[i]
                    )

                    if sim < threshold:
                        topics.append({
                            "topic": f"Topic {len(topics) + 1}",
                            "start_time": valid_segments[start_idx].get("start", 0),
                            "end_time": valid_segments[i - 1].get("end", 0),
                            "text": " ".join(texts[start_idx:i])
                        })
                        start_idx = i

                # Final topic
                topics.append({
                    "topic": f"Topic {len(topics) + 1}",
                    "start_time": valid_segments[start_idx].get("start", 0),
                    "end_time": valid_segments[-1].get("end", 0),
                    "text": " ".join(texts[start_idx:])
                })

            print(f"[DEBUG] Topic segmentation completed: {len(topics)} topics")
            print("[DEBUG] Topics:", topics)
            results["topics"] = topics

            # 6.6 Match topics to frames
            if topics and frame_data and len(caption_embeddings) > 0:
                try:
                    topic_images = match_topic_to_frame(
                        topics,
                        frame_data,
                        caption_embeddings,
                        self.embedder
                    )
                except Exception as e:
                    print(f"⚠️ Topic-image matching failed: {e}")
                    topic_images = []
            else:
                print("⚠️ Skipping topic-image matching due to missing data")
                topic_images = []

            results["topic_images"] = topic_images

            # 6.7 Convert topic images to string for prompt
            images_str = "\n".join(
                [
                    f"{item.get('topic', 'Unknown Topic')} -> {to_web_path(item.get('image', ''))}"
                    for item in topic_images
                    if item.get("image")
                ]
            )

            results["topic_images_str"] = images_str

            # FIXED: use results, not metadata
            topic_images_info = results.get("topic_images_str", "")

            # 7. AI summary
            update_status("Generating final AI summary report...")
            print("[DEBUG] Starting AI summary generation...")

            # This assumes your summarizer method is:
            # generate_summary(self, metadata: dict, topic_images_info=None)
            summary = self.summarizer.generate_summary(results, topic_images_info)

            print(f"[DEBUG] Summary generation completed, length: {len(summary)}")
            results["summary_text"] = summary

            results["status"] = "completed"
            update_status("Analysis Complete!")

            # Save results to JSON
            result_file = self.output_base / f"results_{video_id}.json"
            with open(result_file, "w", encoding="utf-8") as f:
                json.dump(results, f, indent=4, ensure_ascii=False)

            results["result_file"] = str(result_file.absolute())
            return results

        except Exception as e:
            results["status"] = "failed"
            results["error"] = str(e)
            print(f"[{video_id}] Pipeline failed: {e}")
            return results


if __name__ == "__main__":
    print("Video pipeline manager ready.")