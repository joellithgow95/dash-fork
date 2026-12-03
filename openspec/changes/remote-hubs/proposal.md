# Read-only remote hubs

Let the Mac publish personal hub content to Gitea using Git and Git LFS. Dash mirrors the configured Git repository so the same hub appears in Files and agent workspaces. Files can link to the original in Gitea at the selected commit.

## Configure

Add an upstream to one `workspace.catalog.hubs` entry. The Git endpoint is reachable from the sandbox pod and the web endpoint is reachable from the user's browser.

```yaml
workspace:
  catalog:
    hubs:
      - name: project
        upstream:
          git_url: http://gitea.gitea.svc.cluster.local:3000/owner/project.git
          web_url: https://git.example.com/owner/project
sandbox:
  files:
    remoteHubs:
      enabled: true
      credentialsSecret: dash-gitea-read
```

Keep `networkPolicies.enabled` on. The optional Secret provides `GITEA_READ_USERNAME` and `GITEA_READ_TOKEN` to the files service. Give that identity read access to the configured repositories. The browser uses the user's Gitea sign-in for original downloads.

Dash refreshes `main` when a user browses or mounts a remote hub and reuses its most recent mirror if Gitea is unavailable. Remote mounts are read-only. For an LFS file, **Open original** opens the file in Gitea and applies the permissions there. A Gitea-backed hub's Git history is independent of any bare repo previously seeded in Dash, so reconcile the two before switching an existing hub.
