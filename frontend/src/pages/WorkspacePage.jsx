import { useState } from 'react'
import { getProject } from '../api/projects.js'
import { useAsync } from '../hooks/useAsync.js'
import { ErrorNotice, Loading } from '../components/common/States.jsx'
import ConversationPanel from '../components/workspace/ConversationPanel.jsx'
import DraftPanel from '../components/workspace/DraftPanel.jsx'

export default function WorkspacePage({ projectId }) {
  const project = useAsync((signal) => getProject(projectId, { signal }), [projectId])
  const [conversationVersion, setConversationVersion] = useState(0)

  return (
    <>
      <section className="hero hero--compact">
        <div className="container">
          <a className="back-link" href="#/">← All workspaces</a>
          {project.data && (
            <>
              <h1 className="hero__title hero__title--compact">{project.data.title}</h1>
              {project.data.description && <p className="hero__lead">{project.data.description}</p>}
              <dl className="parties">
                <div>
                  <dt>Freelancer</dt>
                  <dd>{project.data.freelancer_name}</dd>
                </div>
                <div>
                  <dt>Client</dt>
                  <dd>{project.data.client_name}</dd>
                </div>
                <div>
                  <dt>Identity</dt>
                  <dd>Demo names, not verified accounts</dd>
                </div>
              </dl>
            </>
          )}
        </div>
      </section>

      <div className="container layout layout--workspace">
        {project.loading && (
          <div className="card">
            <Loading label="Loading workspace…" />
          </div>
        )}
        {project.error && (
          <div className="card">
            <ErrorNotice
              error={project.error}
              onRetry={project.error.code === 'PROJECT_NOT_FOUND' ? undefined : project.reload}
              title={project.error.code === 'PROJECT_NOT_FOUND' ? 'Workspace not found' : 'Could not load the workspace'}
            />
          </div>
        )}
        {project.data && (
          <>
            <ConversationPanel project={project.data} refreshKey={conversationVersion} />
            <DraftPanel projectId={project.data.id} onConversationChanged={() => setConversationVersion((n) => n + 1)} />
          </>
        )}
      </div>
    </>
  )
}
