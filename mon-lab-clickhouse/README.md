# ClickHouse Monitoring Lab

Déploiement local de ClickHouse 25.8 et surveillance de son endpoint /metrics avec Prometheus. La même règle d’alerte sert dans les deux modes de déploiement. Docker Compose fournit aussi Grafana et cAdvisor. Le dossier [terraform](terraform/) fournit une variante préexistante pour démarrer ClickHouse avec le provider Docker.

| Où | Contenu |
|---|---|
| [docker-compose.yml](docker-compose.yml) | ClickHouse, Prometheus, Grafana et cAdvisor |
| [kubernetes/](kubernetes/) | StatefulSet ClickHouse, volume persistant, Services et Deployment Prometheus |
| [prometheus/alerts.yml](prometheus/alerts.yml) | Alertes de disponibilité et de taux de requêtes en échec |
| [prometheus/alerts.test.yml](prometheus/alerts.test.yml) | Test du déclenchement et du retour à la normale |

Les commandes ci-dessous partent de la racine de ce dossier et utilisent PowerShell. Choisir Docker Compose ou Kubernetes pour la démonstration. Utiliser le mode réseau hôte de Docker Compose sur une machine de développement de confiance. Sur Kubernetes, Prometheus est accessible localement par redirection de port. Les alertes s’affichent dans Prometheus.

## Option 1 — Docker Compose

Démarrer Docker en mode conteneurs Linux et vérifier que docker info répond. Le fichier Compose existant utilise le réseau hôte. Sous Docker Desktop, activer cette option dans les paramètres réseau si nécessaire. Pour la démonstration, lancer ClickHouse, Prometheus et Grafana.

~~~powershell
docker compose up -d clickhouse prometheus grafana
docker compose ps
docker compose exec clickhouse clickhouse-client --password test --query "SELECT version()"
~~~

Sur [Prometheus Targets](http://127.0.0.1:9090/targets), attendre que la cible clickhouse soit **UP**. Grafana est disponible sur [le port 3000](http://127.0.0.1:3000). Pour y consulter les métriques du lab, ajouter une source Prometheus avec l’URL http://127.0.0.1:9090.

Le lancement de cAdvisor est facultatif. Sa cible est **DOWN** tant que le conteneur est arrêté. Sur un moteur Linux compatible, lancer docker compose up -d cadvisor. L’alerte de disponibilité surveille uniquement ClickHouse.

## Option 2 — Kubernetes

Prérequis : kubectl, un cluster local disponible et une StorageClass par défaut. Sur Docker Desktop, activer Kubernetes et sélectionner le contexte docker-desktop. Le namespace clickhouse-lab est dédié à ce lab. Vérifier le contexte avant d’appliquer les manifestes.

~~~powershell
kubectl config current-context
kubectl get nodes
kubectl get storageclass
kubectl apply -f kubernetes/namespace.yaml
~~~

Créer le Secret lors de la première installation dans ce namespace. Conserver le Secret pour les prochains redémarrages du lab.

~~~powershell
$labPassword = [guid]::NewGuid().ToString('N')
kubectl -n clickhouse-lab create secret generic clickhouse-credentials --from-literal=CLICKHOUSE_USER=lab "--from-literal=CLICKHOUSE_PASSWORD=$labPassword"
Remove-Variable labPassword
~~~

~~~powershell
kubectl apply -k .
kubectl -n clickhouse-lab rollout status statefulset/clickhouse --timeout=180s
kubectl -n clickhouse-lab rollout status deployment/prometheus --timeout=180s
kubectl -n clickhouse-lab get pods,services,pvc
kubectl -n clickhouse-lab exec clickhouse-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --query "SELECT version()"'
~~~

Dans un deuxième terminal, laisser tourner la redirection de port.

~~~powershell
kubectl -n clickhouse-lab port-forward svc/prometheus 9090:9090
~~~

Attendre **UP** pour clickhouse sur [Prometheus Targets](http://127.0.0.1:9090/targets). Le Service clickhouse donne à Prometheus une cible stable lorsque le StatefulSet est arrêté. Les données ClickHouse restent dans le PVC. Si le PVC reste **Pending**, vérifier la StorageClass et les événements du namespace avec kubectl -n clickhouse-lab get events.

## Démonstration — déclencher et résoudre ClickHouseDown

1. Vérifier que la cible clickhouse est **UP** sur [/targets](http://127.0.0.1:9090/targets) et que ClickHouseDown est inactive sur [/alerts](http://127.0.0.1:9090/alerts).
2. Arrêter uniquement ClickHouse avec la commande correspondant au déploiement.

   | Mode | Arrêt | Redémarrage |
   |---|---|---|
   | Docker Compose | **docker compose stop clickhouse** | **docker compose start clickhouse** |
   | Kubernetes | **kubectl -n clickhouse-lab scale statefulset/clickhouse --replicas=0** | **kubectl -n clickhouse-lab scale statefulset/clickhouse --replicas=1** |

3. Ouvrir [/alerts](http://127.0.0.1:9090/alerts). La collecte et l’évaluation ont lieu toutes les 15 secondes. Dès la détection de la panne, la règle passe en **pending**, puis en **firing** après une minute de panne continue. Prévoir environ 90 à 105 secondes à compter de l’arrêt.
4. Redémarrer ClickHouse. Dès que Prometheus collecte de nouveau ses métriques et réévalue la règle, la cible repasse **UP** et l’alerte redevient **inactive**. Dans l’onglet de requêtes, **up{job="clickhouse"}** vaut 0 pendant la panne et 1 après le retour.

## Vérifier les règles sans arrêter ClickHouse

Avec Docker démarré, depuis la racine du lab :

~~~powershell
docker run --rm --entrypoint /bin/promtool --mount "type=bind,source=$($PWD.Path)/prometheus,target=/rules,readonly" --workdir /rules prom/prometheus:v3.4.0 check rules alerts.yml
docker run --rm --entrypoint /bin/promtool --mount "type=bind,source=$($PWD.Path)/prometheus,target=/rules,readonly" --workdir /rules prom/prometheus:v3.4.0 test rules alerts.test.yml
~~~

Les tests simulent une panne suivie d’une reprise, puis une hausse prolongée des requêtes en échec. La version Kubernetes se rend localement avec **kubectl kustomize .**.

Pour arrêter Docker Compose en conservant les volumes, utiliser **docker compose down**. Sous Kubernetes, arrêter le port-forward avec Ctrl+C et mettre les deux workloads à zéro pour suspendre le lab en conservant les données ClickHouse.

~~~powershell
kubectl -n clickhouse-lab scale deployment/prometheus statefulset/clickhouse --replicas=0
~~~

Relancer avec **kubectl apply -k .**. L’historique Prometheus sur Kubernetes est stocké dans un volume temporaire lié au pod.

[Documentation Kubernetes sur Kustomize](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/) · [Règles d’alerte Prometheus](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/) · [Tests avec promtool](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)
