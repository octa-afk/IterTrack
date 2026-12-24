# Photon no publica imagen oficial: se arma con el jar de la versión fijada.
# Licencia del código: Apache-2.0. Los datos son de OpenStreetMap (ODbL).
# El usuario lo fija quien lo corre (`user:` en el compose) para que /data, que
# es un volumen del host, quede con el dueño correcto.
FROM eclipse-temurin:21.0.13.1_2-jre-noble
ARG PHOTON_VERSION=1.3.0
ARG PHOTON_SHA256=a89707c0045e4807b2a1180e132e68e108d998709f48b6c94b98a6e281f571a5
ADD --checksum=sha256:${PHOTON_SHA256} https://github.com/komoot/photon/releases/download/${PHOTON_VERSION}/photon-${PHOTON_VERSION}.jar /photon/photon.jar
RUN chmod 755 /photon && chmod 644 /photon/photon.jar
WORKDIR /photon
EXPOSE 2322
# JAVA_TOOL_OPTIONS (p. ej. -Xmx1g) lo fija el compose.
ENTRYPOINT ["java", "-jar", "/photon/photon.jar"]
