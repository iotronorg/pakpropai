# Demo accounts (local development only)

Created by `manage.py seed_data`. These accounts and their password are public in this repository, so the
command refuses to run unless `DEBUG` is on. **Never create them on staging or production.**

```bash
docker compose exec web python manage.py seed_data
```

**Password for every account:** `Seed-Login-2026`

Log in to the web app with the phone number **or** the email, plus the password. The one-time code tab works
too: `docker compose logs web | grep "OTP for"`.

## Platform staff: `/admin`

They run the platform and belong to no organization.

| Platform role | Name | Phone | Email |
|---|---|---|---|
| `super_admin` | RealTron Admin | `+923000000001` | `admin@pakprop.local` |
| `ops_admin` | Operations Admin | `+923000000011` | `ops@pakprop.local` |
| `ai_admin` | AI Admin | `+923000000012` | `ai@pakprop.local` |
| `compliance_admin` | Compliance Admin | `+923000000013` | `compliance@pakprop.local` |
| `billing_admin` | Billing Admin | `+923000000014` | `billing@pakprop.local` |
| `support_admin` | Support Admin | `+923000000015` | `support@pakprop.local` |

The super admin can also log in to the Django admin panel: http://localhost:8000/admin/ (phone and password).

## Organization "Bahria Developments": `/w/<organization id>`

Each member sees only this organization, as far as their role allows. None can open `/admin`.

| Organization role | Name | Phone | Email |
|---|---|---|---|
| `owner` | Bahria Developments | `+923000000003` | `info@bahriadev.local` |
| `org_admin` | Usman Tariq | `+923000000021` | `orgadmin@bahriadev.local` |
| `team_manager` | Hina Raza | `+923000000022` | `teammanager@bahriadev.local` |
| `sales_manager` | Bilal Sheikh | `+923000000023` | `salesmanager@bahriadev.local` |
| `crm_operator` | Nadia Iqbal | `+923000000024` | `crm@bahriadev.local` |
| `agent` | Ahmed Khan | `+923000000002` | `ahmed@pakprop.local` |
| `viewer` | Omar Farooq | `+923000000025` | `viewer@bahriadev.local` |

The organization has 5 listings and 10 leads. Four of the leads are assigned to the agent.
There is no account for the `freelance_agent` role.

## Clients: `/client`

Property seekers, with no organization.

| Name | Phone | Email |
|---|---|---|
| Ali Hassan | `+923000000004` | `ali@pakprop.local` |
| Sara Malik | `+923000000005` | `sara@pakprop.local` |

## Your own super admin

`manage.py createsuperuser` asks for a phone number and a password and makes a platform super admin, with the
same access as the seeded one. Use this, with a strong password of your own, on staging and production.

## Running it again

Running `seed_data` again is safe. It adds what is missing and keeps a password you changed. To go back to the
password above, use `docker compose exec web python manage.py changepassword +923000000001`.
