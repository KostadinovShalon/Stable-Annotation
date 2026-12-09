import { useEffect, useRef, useState } from "react";
import * as api from "../api/client";
import type { ProjectListItem, VideoCollection } from "../types";
import { CollectionProjects } from "./CollectionProjects";
import { ModelManager } from "./ModelManager";
import { ProjectThumbnail } from "./ProjectThumbnail";
import { VideoClasses } from "./VideoClasses";

/** Landing screen: open an existing project or upload a video to start a new one. */
export function ProjectPicker({ onOpen }: { onOpen: (projectId: string) => void }) {
  const [projects, setProjects] = useState<ProjectListItem[]>([]);
  const [collections, setCollections] = useState<VideoCollection[]>([]);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const [name, setName] = useState("");
  const [modelsOpen, setModelsOpen] = useState(false);
  const [cardView, setCardView] = useState(false);

  const refresh = async () => {
    try {
      const [videos, groups] = await Promise.all([api.listProjects(), api.listCollections()]);
      setProjects(videos);
      setCollections(groups);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      throw err;
    }
  };

  useEffect(() => {
    void refresh().catch(() => undefined);
  }, []);

  async function handleUpload() {
    const file = fileInput.current?.files?.[0];
    if (!file) {
      setError("choose a video file first");
      return;
    }
    setBusy(true);
    setProgress(0);
    setError(null);
    try {
      const project = await api.createProjectWithProgress(
        file,
        name || file.name.replace(/\.[^.]+$/, ""),
        setProgress,
      );
      onOpen(project.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(projectId: string, evt: React.MouseEvent) {
    evt.stopPropagation();
    if (!confirm("Delete this project? This cannot be undone.")) return;
    await api.deleteProject(projectId);
    await refresh();
  }

  return (
    <div className={`picker${cardView ? " picker--cards" : ""}`}>
      <h1>Stable</h1>
      <p className="picker__subtitle">Point tracking &amp; 2D stabilization</p>
      <button className="link-button" onClick={() => setModelsOpen(true)}>
        Manage model downloads →
      </button>

      <section className="picker__panel">
        <h2>New project</h2>
        <input ref={fileInput} type="file" accept="video/*" disabled={busy} />
        <input
          type="text"
          placeholder="Project name (optional)"
          value={name}
          onChange={(e) => setName(e.target.value)}
          disabled={busy}
        />
        <button onClick={handleUpload} disabled={busy}>
          {busy ? "Uploading…" : "Upload & create"}
        </button>
        {busy && (
          <div className="job-progress" style={{ width: "100%" }}>
            <div className="job-progress__bar" style={{ width: "100%" }}>
              <div
                className="job-progress__fill"
                style={{ width: `${Math.round(progress * 100)}%` }}
              />
            </div>
            <span className="job-progress__label">{Math.round(progress * 100)}%</span>
          </div>
        )}
        {error && <div className="error-text">{error}</div>}
      </section>

      <div className="picker__view-toggle">
        <button aria-pressed={cardView} onClick={() => setCardView((current) => !current)}>
          {cardView ? "List view" : "Card view"}
        </button>
      </div>

      <CollectionProjects collections={collections} projects={projects} refresh={refresh} onOpen={onOpen}
        cardView={cardView} />

      {projects.filter((p) => !collections.some((c) => c.video_ids.includes(p.id))).length > 0 && (
        <section className="picker__panel">
          <h2>Existing projects</h2>
          <ul className={`picker__list${cardView ? " picker__grid" : ""}`}>
            {projects.filter((p) => !collections.some((c) => c.video_ids.includes(p.id))).map((p) => (
              <li key={p.id} className={`picker__item${cardView ? " picker__project-card" : ""}`}
                onClick={() => onOpen(p.id)}>
                {cardView && <ProjectThumbnail project={p} />}
                <span className="picker__item-name">{p.name}</span>
                <span className="picker__item-file">{p.original_filename}</span>
                <span className="picker__item-tracking">
                  {p.tracking_stats ? `${p.tracking_stats.tracked} tracked / ${p.tracking_stats.total} ${p.tracking_stats.total === 1 ? "track" : "tracks"}` : "Tracking stats unavailable"}
                </span>
                <button className="picker__delete" aria-label={`Delete ${p.name}`}
                  onClick={(e) => handleDelete(p.id, e)}>
                  ×
                </button>
                <VideoClasses classes={p.classes} />
              </li>
            ))}
          </ul>
        </section>
      )}

      {modelsOpen && <ModelManager onClose={() => setModelsOpen(false)} />}
    </div>
  );
}
