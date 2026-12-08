import { useState } from "react";
import { frameUrl } from "../api/client";
import type { ProjectListItem } from "../types";

export function ProjectThumbnail({ project, small = false }: {
  project?: ProjectListItem;
  small?: boolean;
}) {
  const [failedSource, setFailedSource] = useState<string | null>(null);
  const source = project && project.thumbnail_frame != null
    ? frameUrl(project.id, project.thumbnail_frame)
    : null;

  return (
    <div className={`project-thumbnail${small ? " project-thumbnail--small" : ""}`}>
      {source && failedSource !== source ? (
        <img src={source} alt={`Preview of ${project?.name}`} loading="lazy"
          onError={() => setFailedSource(source)} />
      ) : (
        <span role="status">{project ? "Thumbnail unavailable" : "No videos yet"}</span>
      )}
    </div>
  );
}
