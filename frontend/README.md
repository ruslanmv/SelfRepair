# SelfRepair console

The web interface: Vite, React 18, plain JSX and TanStack Query.

```mermaid
flowchart LR
    page["surfaces/<br/>pages"] --> hook["hooks/<br/>queries and changes"]
    hook --> client["api/<br/>fetch calls"]
    client -->|"/api/v1"| server["SelfRepair API"]

    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    classDef good fill:#DCFCE7,stroke:#16A34A,color:#14532D
    class page,hook,client core
    class server good
```

## Run it

From the repository root, `make start` runs the console with the API. For the console alone:

```bash
make frontend-install
make frontend-dev
```

It opens on port 3000 and sends `/api` to `http://localhost:8000`. For another address, set `VITE_API_TARGET`.

On WSL with the code under `/mnt/c`, Vite doesn't notice edits. Restart it to see them.

## Check and build

```bash
make frontend-lint
make frontend-build     # static files in frontend/dist
make frontend-docker    # nginx image, serving on port 8080
```

## Folders in `src/`

| Folder | Holds |
|---|---|
| `surfaces/` | One file per page; admin pages in `surfaces/admin/` |
| `features/` | Larger pieces, such as the repository wizard and connections |
| `components/` | Shared parts: layout, icons, notification bell |
| `hooks/`, `api/` | Data loading |
| `styles/` | CSS variables and styles, light and dark |

There is no router library: `App.jsx` chooses the page.

## Sample content

`features/ChatDock.jsx` (Ask AI) and `features/AuditLogDrawer.jsx` (the audit side panel) show fixed sample content and don't call the API. Pages in `surfaces/` use real data, except the small trend lines on Overview, which are decoration.
