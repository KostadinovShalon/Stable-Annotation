import { useRef, useState } from "react";
import * as api from "../api/client";
import type { ProjectListItem, VideoCollection } from "../types";
import { ProjectThumbnail } from "./ProjectThumbnail";
import { VideoClasses } from "./VideoClasses";

interface VideoUpload {
  name: string;
  progress: number;
  status: "queued" | "uploading" | "processing" | "done" | "error";
  error?: string;
  local?: boolean;
}

export function CollectionProjects({ collections, projects, refresh, onOpen, cardView }: {
  collections: VideoCollection[];
  projects: ProjectListItem[];
  refresh: () => Promise<void>;
  onOpen: (projectId: string) => void;
  cardView: boolean;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const projectsById = new Map(projects.map((project) => [project.id, project]));

  async function create() {
    setBusy(true);
    setError(null);
    try {
      await api.createCollection(name, description);
      setName("");
      setDescription("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="picker__panel">
      <h2>Multi-video projects</h2>
      <input placeholder="Project name" value={name} onChange={(e) => setName(e.target.value)} />
      <input placeholder="Description (optional)" value={description} onChange={(e) => setDescription(e.target.value)} />
      <button disabled={busy || !name.trim()} onClick={() => void create()}>Create project</button>
      {error && <div className="error-text">{error}</div>}
      <div className={cardView ? "picker__grid" : "collection-list"}>
        {collections.map((collection) => (
          <CollectionCard key={collection.id} collection={collection} projectsById={projectsById}
            refresh={refresh} onOpen={onOpen} cardView={cardView} />
        ))}
      </div>
    </section>
  );
}

function CollectionCard({ collection, projectsById, refresh, onOpen, cardView }: {
  collection: VideoCollection;
  projectsById: ReadonlyMap<string, ProjectListItem>;
  refresh: () => Promise<void>;
  onOpen: (projectId: string) => void;
  cardView: boolean;
}) {
  const [name, setName] = useState(collection.name);
  const [description, setDescription] = useState(collection.description);
  const [files, setFiles] = useState<File[]>([]);
  const [useLocalPaths, setUseLocalPaths] = useState(false);
  const [paths, setPaths] = useState<string[]>([""]);
  const [directory, setDirectory] = useState("");
  const [recursive, setRecursive] = useState(false);
  const [scannedPaths, setScannedPaths] = useState<string[]>([]);
  const [scannedExpanded, setScannedExpanded] = useState(false);
  const [scanMessage, setScanMessage] = useState<string | null>(null);
  const [uploads, setUploads] = useState<VideoUpload[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [videosExpanded, setVideosExpanded] = useState(false);
  const [uploadDetailsExpanded, setUploadDetailsExpanded] = useState(false);
  const videoStats = collection.videos.map((video) => projectsById.get(video.id)?.tracking_stats);
  const allStatsAvailable = videoStats.every((stats) => stats != null);
  const trackedCount = videoStats.reduce((sum, stats) => sum + (stats?.tracked ?? 0), 0);

  async function act(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function upload() {
    setBusy(true);
    setError(null);
    const uploadOffset = uploads.length;
    setUploads((current) => [
      ...current,
      ...files.map((file): VideoUpload => ({ name: file.name, progress: 0, status: "uploading" })),
    ]);
    const updateUpload = (index: number, patch: Partial<VideoUpload>) => {
      setUploads((current) =>
        current.map((upload, i) => i === uploadOffset + index ? { ...upload, ...patch } : upload),
      );
    };
    try {
      await Promise.all(files.map(async (file, index) => {
        try {
          await api.uploadCollectionVideo(collection.id, file, (fraction) => {
            const progress = Math.max(0, Math.min(1, fraction));
            updateUpload(index, {
              progress,
              status: progress === 1 ? "processing" : "uploading",
            });
          });
          updateUpload(index, { progress: 1, status: "done" });
        } catch (err) {
          updateUpload(index, {
            status: "error",
            error: err instanceof Error ? err.message : String(err),
          });
        }
      }));
      setFiles([]);
      if (fileInput.current) fileInput.current.value = "";
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function scanDirectory() {
    setBusy(true);
    setError(null);
    setScanMessage(null);
    try {
      const result = await api.scanVideoDirectory(collection.id, directory, recursive);
      const existing = new Set([...paths.filter((path) => path.trim()), ...scannedPaths]);
      const added = result.paths.filter((path) => !existing.has(path));
      setScannedPaths((current) => [...current, ...added]);
      setScanMessage(`Found ${result.paths.length} video candidates; added ${added.length} to the pending list.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function addLocalVideos() {
    const selected = [...new Set([...paths.filter((path) => path.trim() !== ""), ...scannedPaths])];
    setBusy(true);
    setError(null);
    const uploadOffset = uploads.length;
    setUploads((current) => [
      ...current,
      ...selected.map((path): VideoUpload => ({
        name: path, progress: 0, status: "queued", local: true,
      })),
    ]);
    try {
      const failed = new Set<string>();
      let nextIndex = 0;
      await Promise.all(Array.from({ length: Math.min(3, selected.length) }, async () => {
        while (nextIndex < selected.length) {
          const index = nextIndex++;
          const path = selected[index];
          setUploads((current) => current.map((upload, i) =>
            i === uploadOffset + index ? { ...upload, status: "processing" } : upload));
          try {
            await api.addLocalCollectionVideo(collection.id, path);
            setUploads((current) => current.map((upload, i) =>
              i === uploadOffset + index ? { ...upload, progress: 1, status: "done" } : upload));
          } catch (err) {
            failed.add(path);
            setUploads((current) => current.map((upload, i) =>
              i === uploadOffset + index
                ? { ...upload, status: "error", error: err instanceof Error ? err.message : String(err) }
                : upload));
          }
        }
      }));
      setPaths([...paths.filter((path) => failed.has(path)), ""]);
      setScannedPaths(scannedPaths.filter((path) => failed.has(path)));
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`collection-card${cardView ? " collection-card--grid" : ""}`}>
      {cardView && <ProjectThumbnail project={projectsById.get(collection.videos[0]?.id)} />}
      <h3>{collection.name}</h3>
      <div className="collection-card__summary">
        {collection.videos.length} {collection.videos.length === 1 ? "video" : "videos"}
        {" · "}{allStatsAvailable ? `${trackedCount} tracked` : "Tracking stats unavailable"}
      </div>
      {cardView && collection.description && (
        <p className="collection-card__description">{collection.description}</p>
      )}
      <details className="collection-card__manage" open={cardView ? undefined : true}>
      <summary hidden={!cardView}>Manage project</summary>
      <div className="collection-card__fields">
      <div className="field-row">
        <input aria-label="Project name" value={name} onChange={(e) => setName(e.target.value)} />
        <input aria-label="Project description" value={description} onChange={(e) => setDescription(e.target.value)} />
        <button disabled={busy || !name.trim()} onClick={() => void act(async () => {
          await api.updateCollection(collection.id, name, description);
        })}>Save</button>
        <button disabled={busy} onClick={() => {
          if (confirm(`Delete "${collection.name}" and all ${collection.videos.length} video projects and their tracks? Uploaded copies are deleted; referenced original files are kept. This cannot be undone.`)) {
            void act(async () => { await api.deleteCollection(collection.id); });
          }
        }}>Delete project</button>
      </div>
      <div className="field-row">
        <input ref={fileInput} type="file" accept="video/*" multiple disabled={busy || useLocalPaths}
          aria-label="Add videos"
          onChange={(e) => {
            const selected = Array.from(e.target.files ?? []);
            setFiles((current) => [...current, ...selected]);
            e.target.value = "";
          }} />
        <button disabled={busy || useLocalPaths || files.length === 0} onClick={() => void upload()}>
          {busy ? "Working…" : "Upload videos"}
        </button>
        <label>
          <input type="checkbox" checked={useLocalPaths} disabled={busy}
            onChange={(e) => setUseLocalPaths(e.target.checked)} />
          Keep original video paths
        </label>
      </div>
      {useLocalPaths ? (
        <div>
          <p>Enter absolute paths on the server, one video per field. Originals are not copied.</p>
          <div className="field-row">
            <input aria-label="Directory path" placeholder="Absolute directory path"
              value={directory} disabled={busy} onChange={(e) => setDirectory(e.target.value)} />
            <label>
              <input type="checkbox" checked={recursive} disabled={busy}
                onChange={(e) => setRecursive(e.target.checked)} />
              Include subdirectories
            </label>
            <button disabled={busy || !directory.trim()} onClick={() => void scanDirectory()}>
              Scan directory
            </button>
          </div>
          {scanMessage && <p role="status">{scanMessage}</p>}
          {scannedPaths.length > 0 && (
            <details open={scannedExpanded} onToggle={(e) => setScannedExpanded(e.currentTarget.open)}>
              <summary>{scannedPaths.length} scanned videos pending</summary>
              {scannedExpanded && (
                <>
              <button disabled={busy} onClick={() => setScannedPaths([])}>Clear scanned videos</button>
              <ul className="picker__list">
                {scannedPaths.map((path) => (
                  <li className="field-row" key={path}>
                    <span>{path}</span>
                    <button disabled={busy} aria-label={`Remove scanned video: ${path}`}
                      onClick={() => setScannedPaths((current) => current.filter((item) => item !== path))}>
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
                </>
              )}
            </details>
          )}
          {paths.map((path, index) => (
            <div className="field-row" key={index}>
              <input aria-label={`Video path ${index + 1}`} placeholder="Absolute video path"
                value={path} disabled={busy} onChange={(e) => {
                  const value = e.target.value;
                  setPaths((current) => {
                    const next = current.map((item, i) => i === index ? value : item);
                    if (index === current.length - 1 && value.trim()) next.push("");
                    return next;
                  });
                }} />
              {index < paths.length - 1 && (
                <button disabled={busy} onClick={() => setPaths((current) => current.filter((_, i) => i !== index))}>
                  Remove
                </button>
              )}
            </div>
          ))}
          <button disabled={busy || (!scannedPaths.length && !paths.some((path) => path.trim()))}
            onClick={() => void addLocalVideos()}>
            {busy ? "Working…" : "Submit paths"}
          </button>
        </div>
      ) : (
        <p>Select more videos from any folder to add to this project. Existing videos are kept.</p>
      )}
      {files.length > 0 && (
        <ul className="picker__list" aria-label="Videos waiting to upload">
          {files.map((file, index) => (
            <li key={index} className="field-row">
              <span>{file.name}</span>
              <button disabled={busy} aria-label={`Remove pending video: ${file.name}`}
                onClick={() => setFiles((current) => current.filter((_, i) => i !== index))}>
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <div className="error-text">{error}</div>}
      </div>
      </details>
      {uploads.length > 0 && (
        <>
        {uploads.length > 50 && (
          <button onClick={() => setUploadDetailsExpanded((expanded) => !expanded)}
            aria-expanded={uploadDetailsExpanded}>
            {uploadDetailsExpanded ? "Hide" : "Show"} results ({uploads.filter((upload) => upload.status === "done").length} completed,
            {" "}{uploads.filter((upload) => upload.status === "error").length} failed / {uploads.length})
          </button>
        )}
        {(uploads.length <= 50 || uploadDetailsExpanded) && (
        <ul className="collection-uploads">
          {uploads.map((upload, index) => (
            <li key={index} className="collection-uploads__item">
              <div className="collection-uploads__heading">
                <span className="collection-uploads__name">{upload.name}</span>
                <span className={upload.status === "error" ? "error-text" : ""} aria-live="polite">
                  {upload.status === "queued" && "Waiting…"}
                  {upload.status === "uploading" && `Uploading ${Math.round(upload.progress * 100)}%`}
                  {upload.status === "processing" && "Processing…"}
                  {upload.status === "done" && (upload.local ? "Added" : "Uploaded")}
                  {upload.status === "error" && `Failed: ${upload.error}`}
                </span>
              </div>
              <div
                className="job-progress__bar collection-uploads__bar"
                role="progressbar"
                aria-label={`Upload progress: ${upload.name}`}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(upload.progress * 100)}
              >
                <div className="job-progress__fill" style={{ width: `${upload.progress * 100}%` }} />
              </div>
            </li>
          ))}
        </ul>
        )}
        </>
      )}
      {collection.videos.length > 0 && (
        <>
          <div className="export-links">
            <a href={api.collectionExportUrl(collection.id, "csv")} download>Export tracks CSV</a>
            <a href={api.collectionExportUrl(collection.id, "json")} download>JSON</a>
            <a href={api.collectionExportUrl(collection.id, "coco")} download>COCO</a>
          </div>
          <button
            aria-expanded={videosExpanded}
            aria-controls={`collection-videos-${collection.id}`}
            onClick={() => setVideosExpanded((expanded) => !expanded)}
          >
            {videosExpanded ? "Hide videos" : "Show videos"}
          </button>
          <ul id={`collection-videos-${collection.id}`} className="picker__list" hidden={!videosExpanded}>
            {collection.videos.map((video) => {
              const project = projectsById.get(video.id);
              const stats = project?.tracking_stats;
              return (
                <li key={video.id} className="picker__item" onClick={() => onOpen(video.id)}>
                  {cardView && videosExpanded && <ProjectThumbnail project={project} small />}
                  <span className="picker__item-name">{video.name}</span>
                  <span className="picker__item-file">{video.original_filename}</span>
                  <span className="picker__item-tracking">
                    {stats ? `${stats.tracked} tracked / ${stats.total} ${stats.total === 1 ? "track" : "tracks"}` : "Tracking stats unavailable"}
                  </span>
                  <VideoClasses classes={project?.classes} />
                </li>
              );
            })}
          </ul>
        </>
      )}
    </div>
  );
}
