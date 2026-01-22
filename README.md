# PA Strata Object Import Utility

A TUI tool for importing address objects into Palo Alto Networks platforms.

![Screenshot](docs/screenshots/main.png)

## Setup

```bash
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## Usage

```bash
python run_tui.py
```

## Import File Format

CSV file with the following columns:

| Column | Description | Example |
|--------|-------------|---------|
| `value` | Address value (IP, CIDR, range, FQDN, wildcard) | `192.168.1.0/24` |
| `name` | Object name (auto-generated if empty) | `web-servers` |
| `address_group` | Group membership (pipe-delimited) | `Servers\|DMZ` |
| `tags` | Tags to apply (pipe-delimited) | `prod\|critical` |
| `device_group` | Target device group | `Shared` |

### Supported Address Types

- IPv4/IPv6 hosts: `192.168.1.1/32`, `2001:db8::1/128`
- Networks: `10.0.0.0/8`, `2001:db8::/32`
- Ranges: `192.168.1.1-192.168.1.50`
- Wildcards: `10.182.1.1/0.127.248.0`
- FQDNs: `app.example.com`

### Sample CSV

```csv
value,name,address_group,tags,device_group
192.168.80.150/32,host1,Servers|Mgmt,prod|critical,Shared
10.0.0.0/24,corp-network,Internal,corp,Shared
app.example.com,app-fqdn,Public_FQDNs,public|dns,Shared

```

## Reconcile Staged Object with Exisiting Objects

```mermaid
flowchart TD
    A[Staged Entries] --> B[Reconcile Module]
    C[Panorama Data] --> B
    B --> D[Analysis Results]
    D --> E[Addresses to Create]
    D --> F[Addresses Already Exist by Name]
    D --> G[Addresses with Duplicate Values]
    D --> H[Address Groups to Create/Update]
    D --> I[Tags to Create]
```
## Push to Destination System

```mermaid
flowchart TD
    A[User Initiates Push] --> B{Source}
    B -->|ReconcileScreen| C[Push Button]
    B -->|Menu Option| D[Push Menu Handler]
    C --> E[Load Reconciliation Result]
    D --> F[Run Reconcile First]
    F --> E
    E --> G[Get Last Connection Credentials]
    G --> H[Connect to Panorama]
    H --> I[Push Tags]
    I --> J[Push Address Objects]
    J --> K[Create/Update Address Groups]
    K --> L[Show Results]
    
    I -->|Error| M[Log Error Continue]
    J -->|Error| M
    K -->|Error| M
    M --> N[Report All Errors at End]
```


## TODO

- [X] Validate csv format
- [X] Identify duplicates in import files
- [X] Normalized import to json with errors
- [ ] Modify csv import object before push
- [ ] Connect to destination system and pull list of object 
- [ ] Reconcile detination objects with staged import
- [ ] Push to Panorama
- [ ] Push to Firewall
- [ ] Push to Strata Cloud Manager
