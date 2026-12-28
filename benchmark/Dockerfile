FROM eclipse-temurin:17-jdk-jammy AS build
WORKDIR /src
COPY kafka-streams-demo/gradle gradle
COPY kafka-streams-demo/gradlew kafka-streams-demo/*.gradle kafka-streams-demo/gradle.properties ./
COPY kafka-streams-demo/src/main src/main
RUN sh gradlew --no-daemon shadowJar && cp build/libs/*-all.jar /demo.jar

FROM eclipse-temurin:17-jre-jammy AS jre
FROM python:3.12-slim-bookworm
COPY --from=jre /opt/java/openjdk /opt/java/openjdk
RUN pip install --no-cache-dir confluent-kafka==2.8.2
WORKDIR /lab
COPY --from=build /demo.jar .
COPY benchmark/*.py ./
ENTRYPOINT ["python", "-u", "run.py"]
