import { projectHref } from '../../hooks/useHashRoute.js'
import { formatDateTime } from '../../lib/format.js'

export default function ProjectList({ projects }) {
  return (
    <ul className="project-list">
      {projects.map((p) => (
        <li key={p.id}>
          <a className="project-item" href={projectHref(p.id)}>
            <div className="project-item__main">
              <p className="project-item__title">{p.title}</p>
              <p className="project-item__parties">
                {p.freelancer_name} <span className="muted">and</span> {p.client_name}
              </p>
            </div>
            <div className="project-item__meta">
              <span className={`badge${p.has_draft ? ' badge--draft' : ''}`}>{p.has_draft ? 'Draft' : 'No draft'}</span>
              <span className="muted">
                {p.message_count} message{p.message_count === 1 ? '' : 's'} · {formatDateTime(p.updated_at)}
              </span>
            </div>
          </a>
        </li>
      ))}
    </ul>
  )
}
