def match_topic_to_frame(topics, frame_data, caption_embeddings, embedder):
    topic_images = []

    if not topics or not frame_data or len(caption_embeddings) == 0:
        return []

    # Build valid frame list aligned with caption embeddings
    valid_frames = []
    for item in frame_data:
        caption = item.get("caption", "").strip()
        frame_path = item.get("frame_path")
        if caption and frame_path:
            valid_frames.append({
                "frame_path": frame_path,
                "caption": caption
            })

    if not valid_frames:
        return []

    # Safety: keep both lists aligned
    usable_count = min(len(valid_frames), len(caption_embeddings))
    valid_frames = valid_frames[:usable_count]
    caption_embeddings = caption_embeddings[:usable_count]

    for topic in topics:
        topic_text = topic.get("text", "").strip()
        topic_name = topic.get("topic", "Unknown")

        if not topic_text:
            # fallback: just take first frame
            topic_images.append({
                "topic": topic_name,
                "image": valid_frames[0]["frame_path"],
                "caption": valid_frames[0]["caption"]
            })
            continue

        topic_emb = embedder.get_embeddings([topic_text])[0]

        best_score = -1
        best_frame = valid_frames[0]["frame_path"]
        best_caption = valid_frames[0]["caption"]

        for i, cap_emb in enumerate(caption_embeddings):
            sim = embedder.compute_similarity(topic_emb, cap_emb)

            if sim > best_score:
                best_score = sim
                best_frame = valid_frames[i]["frame_path"]
                best_caption = valid_frames[i]["caption"]

        print("----- TOPIC IMAGE DEBUG -----")
        print("Topic:", topic_name)
        print("Best score:", best_score)
        print("Best caption:", best_caption)
        print("Best frame:", best_frame)
        print("-----------------------------")

        topic_images.append({
            "topic": topic_name,
            "image": best_frame,
            "caption": best_caption
        })

    return topic_images