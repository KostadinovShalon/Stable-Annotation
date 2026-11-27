import { useRef, useState } from "react";
import * as api from "../api/client";
import type { VideoCollection } from "../types";

export function CollectionProjects({ collections, refresh, onOpen }: {
  collections: VideoCollection[];
  refresh: () => Promise<void>;
  onOpen: (projectId: string) => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
      {collections.map((collection) => (
        <CollectionCard key={collection.id} collection={collection} refresh={refresh} onOpen={onOpen} />
      ))}
    </section>
  );
}

function CollectionCard({ collection, refresh, onOpen }: {
  collection: VideoCollection;
  refresh: () => Promise<void>;
  onOpen: (projectId: string) => void;
}) {
  const [name, setName] = useState(collection.name);
  const [description, setDescription] = useState(collection.description);
  const [files, setFiles] = useState<File[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
    try {
      const result = await api.uploadCollectionVideos(collection.id, files);
      await refresh();
      setFiles([]);
      if (fileInput.current) fileInput.current.value = "";
      if (result.errors.length) {
        setError(result.errors.map((e) => `${e.file}: ${e.error}`).join("; "));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel-section">
      <h3>{collection.name}</h3>
      <div className="field-row">
        <input aria-label="Project name" value={name} onChange={(e) => setName(e.target.value)} />
        <input aria-label="Project description" value={description} onChange={(e) => setDescription(e.target.value)} />
        <button disabled={busy || !name.trim()} onClick={() => void act(async () => {
          await api.updateCollection(collection.id, name, description);
        })}>Save</button>
        <button disabled={busy} onClick={() => {
          if (confirm(`Delete "${collection.name}" and all ${collection.videos.length} videos and their tracks? This cannot be undone.`)) {
            void act(async () => { await api.deleteCollection(collection.id); });
          }
        }}>Delete project</button>
      </div>
      <div className="field-row">
        <input ref={fileInput} type="file" accept="video/*" multiple disabled={busy}
          onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />
        <button disabled={busy || files.length === 0} onClick={() => void upload()}>
          {busy ? "Working…" : "Upload videos"}
        </button>
      </div>
      {error && <div className="error-text">{error}</div>}
      {collection.videos.length > 0 && (
        <>
          <div className="export-links">
            <a href={api.collectionExportUrl(collection.id, "csv")} download>Export tracks CSV</a>
            <a href={api.collectionExportUrl(collection.id, "json")} download>JSON</a>
            <a href={api.collectionExportUrl(collection.id, "coco")} download>COCO</a>
          </div>
          <ul className="picker__list">
            {collection.videos.map((video) => (
              <li key={video.id} className="picker__item" onClick={() => onOpen(video.id)}>
                <span className="picker__item-name">{video.name}</span>
                <span className="picker__item-file">{video.original_filename}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
