terraform {
  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 3.0"
    }
  }
}

provider "docker" {
  host = "npipe:////./pipe/docker_engine"
}

resource "docker_image" "ch" {
  name = "clickhouse/clickhouse-server:25.8"
  keep_locally = true
}

resource "docker_volume" "data" {
  name = "tf-ch-data"
}

resource "docker_container" "ch" {
  name  = "tf-clickhouse"
  image = docker_image.ch.image_id
  env   = ["CLICKHOUSE_PASSWORD=test"]

  ports {
    internal = 8123
    external = 8126
  }

  volumes {
    volume_name    = docker_volume.data.name
    container_path = "/var/lib/clickhouse"
  }
}