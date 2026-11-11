import { listProjects } from '../../api/projects.js'
import { useAsync } from '../../hooks/useAsync.js'
import { projectHref } from '../../hooks/useHashRoute.js'
import { EmptyState, ErrorNotice, Loading } from '../common/States.jsx'
import ProjectCreateForm from './ProjectCreateForm.jsx'
import ProjectList from './ProjectList.jsx'

export default function ProjectsPanel() {
  const projects = useAsync((signal) => listProjects({ signal }), [])

  return (
    <div className="stack">
      <section className="card" aria-labelledby="new-project-title">
        <div className="card__head">
          <h2 id="new-project-title" className="card__title">New workspace</h2>
        </div>
        <p className="card__text card__text--spaced">
          A workspace holds one project's conversation and its agreement draft. Names are display names for this
          local demo, not verified accounts.
        </p>
        <ProjectCreateForm onCreated={(p) => (window.location.hash = projectHref(p.id))} />
      </section>

      <section className="card" aria-labelledby="projects-title">
        <div className="card__head">
          <h2 id="projects-title" className="card__title">Workspaces</h2>
        </div>
        {projects.loading && <Loading label="Loading workspaces…" />}
        {projects.error && <ErrorNotice error={projects.error} onRetry={projects.reload} title="Could not load workspaces" />}
        {projects.data && projects.data.length === 0 && (
          <EmptyState title="No workspaces yet">Create one above to start a project conversation.</EmptyState>
        )}
        {projects.data && projects.data.length > 0 && <ProjectList projects={projects.data} />}
      </section>
    </div>
  )
}
