# BUILDWISE의 EC2 벡터 검색

## 현재 배포

PC와 가구 상담은 운영 EC2 안에서 Qdrant 내장 모드를 사용한다. 2026-12-06 확인 시 백엔드와 배포 타이머가 실행 중이었고, 가구 컬렉션에 카드 12건이 있었다. PC 문서 벡터 캐시도 존재했다. 해당 인스턴스에서 TCP 6333·6334를 수신하는 프로세스는 없었다. 배포 완료 마커인 `/var/www/buildwise/.buildwise-commit`은 없어 마커로 운영 리비전을 확인할 수 없었다.

| 구분 | 저장소에서 쓰는 자료 | 운영 시 읽는 위치 |
|---|---|---|
| PC 상담 | 배포용 문단·제조사 자료·임베딩 모델 설정 | 백엔드 시작 후 첫 검색에서 자료와 벡터를 프로세스 메모리의 Qdrant에 적재한다. EC2는 `backend/.cache/rag-model-cache/pc-consultation-dpr-v1.npz`를 재사용한다. 색인 준비 중에는 키워드 검색도 가능하다. |
| 가구 상담 | 기본 상담 카드와 보조 카드, 출처와 모델 설정 | 2026-12-06 EC2의 `backend/.cache/qdrant-interior`에서 확인한 `buildwise_interior_consultation`은 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` 384차원 색인이다. |
| 학습·평가 | `data/rag/training`, `evaluation`, 일부 `staging` 자료 | 실험을 재현하는 데 쓴다. 실험 미리보기와 운영 상담에서 선택하는 자료가 다르다. |

`data/rag`는 자료와 모델을 버전 관리하는 위치다. 배포 스크립트가 배포 대상 리비전의 `backend`와 `data`를 함께 읽고, 자료나 모델이 달라지면 색인을 준비한다. PC는 운영 검색에서도 원문을 읽는다. 폴더를 통째로 지우면 재배포와 검색에 영향을 준다. [EC2 배포 스크립트](../../scripts/deploy-ec2.sh) · [PC 검색](../../backend/app/domains/hardware/pc_consultation/advisor.py) · [가구 검색](../../backend/app/domains/interior/consultation/retrieval.py)

## 별도 Qdrant 서버가 필요할 때

로컬 가구 상담은 학습한 BGE-M3로 전환했다. 문서와 질문에 같은 1,024차원 체크포인트를 사용한다. 위 표는 앞서 확인한 EC2 상태다. 이 리비전을 배포하면 기존 스크립트가 체크포인트 지문 변경을 감지해 새 경로에 색인을 준비하고 검사한 뒤 전환한다. 후속 재학습 후보는 별도 색인으로 검증하며 기본 승격은 보류했다. [가구 모델과 검증 기록](../../data/rag/models/interior_bge_conditions/README.md)

현재처럼 백엔드 한 개를 운영한다면 내장 모드를 그대로 쓸 수 있다. 여러 백엔드가 같은 색인을 조회하거나 앱 재시작과 색인 수명을 분리하려면 아래 순서로 전환한다. 다음 명령은 백엔드가 EC2 호스트의 systemd 서비스로 실행되는 구성을 전제로 한다.

1. EC2에 접속한다. 기존 SSH 접속을 쓰거나, 인스턴스가 SSM 관리 노드로 등록되어 있고 접속 권한이 있다면 EC2 콘솔에서 **연결 → Session Manager**를 선택한다. 먼저 현재 서비스를 확인한다. [AWS 접속 안내](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-sessions-start.html)

   ```sh
   systemctl is-active buildwise.service buildwise-deploy.timer
   curl -fsS http://127.0.0.1:8000/api/health
   ss -ltn '( sport = :6333 or sport = :6334 )'
   ```

2. 같은 EC2에 Docker와 영속 EBS 저장공간을 준비한다. 아래의 `/mnt/qdrant`는 마운트한 EBS 경로다. `/etc/buildwise/qdrant.env`에는 임의로 생성한 강한 키를 `QDRANT__SERVICE__API_KEY`로 설정하고 읽기 권한을 운영자로 제한한다. 프로젝트 클라이언트와 컬렉션 메타데이터·하이브리드 검색 호환성을 시험한 서버 이미지 태그 또는 다이제스트를 `QDRANT_IMAGE`로 지정한다. 호스트의 루프백에만 연결하므로 EC2 보안 그룹에 6333·6334 인바운드 규칙을 추가할 필요가 없다. [Qdrant 설치](https://qdrant.tech/documentation/quickstart/) · [인증과 네트워크 보안](https://qdrant.tech/documentation/security/)

   ```sh
   : "${QDRANT_IMAGE:?호환성을 확인한 qdrant/qdrant 이미지 태그 또는 다이제스트를 지정하세요}"
   mountpoint -q /mnt/qdrant &&
     sudo docker run -d --name buildwise-qdrant --restart unless-stopped \
       -p 127.0.0.1:6333:6333 \
       --mount type=bind,src=/mnt/qdrant,dst=/qdrant/storage \
       --env-file /etc/buildwise/qdrant.env "$QDRANT_IMAGE"
   curl -fsS http://127.0.0.1:6333/readyz
   ```

3. **앱 연결 코드를 먼저 준비한다.** 현재 PC와 가구의 생성자는 메모리와 파일 경로를 직접 연다. 원격 모드에서는 두 경로가 `QdrantClient(url="http://127.0.0.1:6333", api_key=...)`를 사용하도록 구현하고, 서버 주소와 읽기 키는 백엔드 환경으로 주입한다. 현재 코드에 `QDRANT_URL`만 추가해도 접속 대상은 바뀌지 않는다. 백엔드가 컨테이너로 옮겨가면 같은 Docker 네트워크의 서비스 이름을 사용한다. 서로 다른 EC2에 두면 사설 주소·TLS를 사용하고, 보안 그룹은 백엔드 보안 그룹에서 오는 연결만 허용한다.

4. 운영 전환 전에 **별도의 버전별 컬렉션**에 적재한다. PC와 가구의 임베딩 모델·리비전을 각각 보존한다. 프로젝트의 `QdrantStore`로 기존 적재 과정을 재사용하면 같은 청크 ID, 출처, 필터, `dense`와 `lexical` 벡터, 모델 메타데이터를 유지할 수 있다. 운영 백엔드는 기존 컬렉션을 읽고 적재 작업만 쓰기 키로 실행하도록 분리한다. 내장 모드의 SQLite 디렉터리를 서버 저장 디렉터리로 복사하는 방식은 쓰지 않는다. [프로젝트 컬렉션 정의](../../backend/app/rag/qdrant_store.py)

5. 로컬과 원격의 문서 건수·모델 메타데이터를 대조한다. 같은 PC·가구 질문에서 근거와 출처를 조회하고, 백엔드 재시작 후에도 검색되는지 확인한다. 통과하면 컬렉션 별칭을 새 버전으로 전환하고 배포 스크립트의 색인 갱신 대상도 바꾼다. 이전 컬렉션과 기존 내장 색인은 복구가 확인될 때까지 보관한다. 서버 스냅샷은 EC2 밖에도 백업한다. [Qdrant 스냅샷](https://qdrant.tech/documentation/operations/snapshots/)
